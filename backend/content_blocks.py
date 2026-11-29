"""Admin-editable copy for the service hubs, /delhi-ncr and any service/place page.

One document per page in the `content_blocks` collection, keyed by the page's
primary path:

    custom_intro_md      Markdown shown under the page introduction
    custom_sections_md   Markdown sections shown above the FAQ
    custom_faqs          [{"q": ..., "a": ...}] shown first in the FAQ (and in its schema)

The block is rendered in the server HTML and embedded in the page payload, so
unique copy for a page needs neither a code change nor a deployment. The stored
title, description and body of the page itself are not touched.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from live_service_catalog import canonical_service_path

COLLECTION = "content_blocks"
MAX_INTRO = 6_000
MAX_SECTIONS = 40_000
MAX_FAQS = 12
MAX_QUESTION = 300
MAX_ANSWER = 2_500
MAX_BULK = 100

_PATH = re.compile(r"^/[a-z0-9]+(?:-[a-z0-9]+)*(?:/[a-z0-9]+(?:-[a-z0-9]+)*)?$")
_DANGEROUS = re.compile(r"<\s*(script|iframe|object|embed|style|form|input|img|svg|link|meta)\b|javascript:|on\w+\s*=|data:text/html", re.I)


class FaqInput(BaseModel):
    q: str = ""
    a: str = ""


class ContentBlockInput(BaseModel):
    path: str
    custom_intro_md: str = ""
    custom_sections_md: str = ""
    custom_faqs: list[FaqInput] = Field(default_factory=list)


class BulkInput(BaseModel):
    blocks: list[ContentBlockInput] = Field(default_factory=list)


def _markdown(value: str, limit: int, label: str) -> str:
    text = re.sub(r"<[^>]+>", "", str(value or "")).replace("\r\n", "\n").strip()
    if _DANGEROUS.search(text):
        raise HTTPException(status_code=400, detail=f"{label} contains unsafe HTML or script content")
    if len(text) > limit:
        raise HTTPException(status_code=400, detail=f"{label} is longer than {limit:,} characters")
    return text


def clean_input(payload: ContentBlockInput) -> dict:
    """Validated, storable fields. Raw HTML is removed; only Markdown is kept."""
    faqs = []
    for index, row in enumerate(payload.custom_faqs, start=1):
        question = _markdown(row.q, MAX_QUESTION, f"Question {index}")
        answer = _markdown(row.a, MAX_ANSWER, f"Answer {index}")
        if not question and not answer:
            continue
        if not question or not answer:
            raise HTTPException(status_code=400, detail=f"FAQ {index} needs both a question and an answer")
        faqs.append({"q": question, "a": answer})
    if len(faqs) > MAX_FAQS:
        raise HTTPException(status_code=400, detail=f"At most {MAX_FAQS} questions per page")
    return {"custom_intro_md": _markdown(payload.custom_intro_md, MAX_INTRO, "Introduction"),
            "custom_sections_md": _markdown(payload.custom_sections_md, MAX_SECTIONS, "Sections"),
            "custom_faqs": faqs}


def normalise_path(value: str) -> str:
    """Accept a pasted URL or path; return the lower-case path without query or slash."""
    text = str(value or "").strip()
    text = re.sub(r"^https?://[^/]+", "", text, flags=re.I).split("?", 1)[0].split("#", 1)[0]
    text = "/" + text.strip("/").lower()
    if not _PATH.fullmatch(text):
        raise HTTPException(status_code=400, detail="Enter the page address, for example /freelancer-app-developer or /freelancer-app-developer/gurgaon-india")
    return text


def public_block(doc: dict | None) -> dict | None:
    if not doc:
        return None
    block = {key: doc.get(key) for key in ("path", "custom_intro_md", "custom_sections_md", "custom_faqs", "updated_at")}
    if not (block["custom_intro_md"] or block["custom_sections_md"] or block["custom_faqs"]):
        return None
    return block


async def fetch_block(db, path: str) -> dict | None:
    """The public block saved for a page's primary path, or None."""
    doc = await getattr(db, COLLECTION).find_one({"path": path}, {"_id": 0})
    return public_block(doc)


def build_router(*, db, get_current_admin, service_map: dict, city_map: dict, fallback_content, static_pages=("/delhi-ncr",)):
    router = APIRouter()
    collection = getattr(db, COLLECTION)

    async def target(value: str) -> dict:
        """Resolve an entered address to the page that owns the block."""
        path = normalise_path(value)
        parts = path.strip("/").split("/")
        if path in static_pages:
            return {"path": path, "kind": "page", "title": path, "indexable": True}
        if len(parts) == 1 and parts[0] in service_map:
            primary = canonical_service_path(path)
            if primary.strip("/") not in service_map:
                primary = path
            return {"path": primary, "kind": "hub", "title": service_map[primary.strip("/")].get("name", primary), "indexable": True}
        if len(parts) == 2 and parts[0] in service_map:
            from location_resolver import resolve_location
            resolution = await resolve_location(db, path, service_map=service_map, city_map=city_map, fallback_content=fallback_content)
            if resolution.kind == "redirect":
                resolution = await resolve_location(db, resolution.path, service_map=service_map, city_map=city_map, fallback_content=fallback_content, follow_locality=False)
            if resolution.kind == "page":
                content = (resolution.doc or {}).get("content") or {}
                return {"path": resolution.path, "kind": "location", "title": content.get("h1") or content.get("title") or resolution.path,
                        "indexable": resolution.indexable}
        raise HTTPException(status_code=404, detail="No service hub, /delhi-ncr or service/place page exists at this address")

    async def save(payload: ContentBlockInput, admin: dict) -> dict:
        page = await target(payload.path)
        fields = clean_input(payload)
        now = datetime.now(timezone.utc).isoformat()
        if not (fields["custom_intro_md"] or fields["custom_sections_md"] or fields["custom_faqs"]):
            await collection.delete_one({"path": page["path"]})
            return {"page": page, "block": None, "deleted": True}
        await collection.update_one({"path": page["path"]},
                                    {"$set": {**fields, "path": page["path"], "kind": page["kind"], "updated_at": now, "updated_by": admin.get("email", "admin")},
                                     "$setOnInsert": {"created_at": now}}, upsert=True)
        return {"page": page, "block": {"path": page["path"], **fields, "updated_at": now}, "deleted": False}

    @router.get("/admin/content-blocks")
    async def list_blocks(admin: dict = Depends(get_current_admin)):
        rows = await collection.find({}, {"_id": 0}).sort("path", 1).to_list(2000)
        return {"blocks": [{"path": row.get("path"), "kind": row.get("kind"), "updated_at": row.get("updated_at"), "updated_by": row.get("updated_by"),
                            "intro_chars": len(row.get("custom_intro_md") or ""), "sections_chars": len(row.get("custom_sections_md") or ""),
                            "faqs": len(row.get("custom_faqs") or [])} for row in rows],
                "limits": {"intro": MAX_INTRO, "sections": MAX_SECTIONS, "faqs": MAX_FAQS, "question": MAX_QUESTION, "answer": MAX_ANSWER}}

    @router.get("/admin/content-blocks/item")
    async def get_block(path: str = Query(..., max_length=300), admin: dict = Depends(get_current_admin)):
        page = await target(path)
        doc = await collection.find_one({"path": page["path"]}, {"_id": 0})
        empty = {"path": page["path"], "custom_intro_md": "", "custom_sections_md": "", "custom_faqs": []}
        return {"page": page, "block": {**empty, **{key: value for key, value in (doc or {}).items() if key in {*empty, "updated_at", "updated_by"}}}, "saved": bool(doc)}

    @router.put("/admin/content-blocks/item")
    async def put_block(payload: ContentBlockInput, admin: dict = Depends(get_current_admin)):
        return await save(payload, admin)

    @router.delete("/admin/content-blocks/item")
    async def delete_block(path: str = Query(..., max_length=300), admin: dict = Depends(get_current_admin)):
        result = await collection.delete_one({"path": normalise_path(path)})
        return {"deleted": bool(getattr(result, "deleted_count", 0))}

    @router.put("/admin/content-blocks/bulk")
    async def put_blocks(payload: BulkInput, admin: dict = Depends(get_current_admin)):
        """Save several pages at once; nothing is written unless every entry is valid."""
        if not payload.blocks or len(payload.blocks) > MAX_BULK:
            raise HTTPException(status_code=400, detail=f"Send between 1 and {MAX_BULK} blocks")
        for index, block in enumerate(payload.blocks, start=1):
            try:
                await target(block.path)
                clean_input(block)
            except HTTPException as error:
                raise HTTPException(status_code=error.status_code, detail=f"Block {index} ({block.path}): {error.detail}")
        results = [await save(block, admin) for block in payload.blocks]
        return {"saved": [row["page"]["path"] for row in results if not row["deleted"]], "removed": [row["page"]["path"] for row in results if row["deleted"]]}

    @router.get("/content-block")
    async def public_content_block(response: Response, path: str = Query(..., max_length=300)):
        """Used by the browser app after client-side navigation only; a page opened
        directly carries its block in the HTML."""
        response.headers["Cache-Control"] = "public, max-age=300"
        try:
            clean = normalise_path(path)
        except HTTPException:
            return {"block": None}
        return {"block": await fetch_block(db, canonical_service_path(clean))}

    return router
