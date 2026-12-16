// WhatsApp opening line for the /free-quote page.
//
// The page used to tell every visitor "I came from your ad", also those who
// arrived from Google search, the Business Profile or a link. The line is now
// neutral, names the service the visitor chose, and mentions an ad only when
// the visit really carries an ad click (click ID or a paid utm_medium).
const SERVICE_TEXT = {
  website: "a website",
  app: "a mobile app",
  marketing: "digital marketing and SEO",
};

const AD_NETWORKS = [
  [/^(google|googleads|google-ads|adwords|gads)$/, "Google"],
  [/^(bing|microsoft|msn)$/, "Bing"],
  [/^(facebook|fb|meta)$/, "Facebook"],
  [/^(instagram|ig)$/, "Instagram"],
  [/^linkedin$/, "LinkedIn"],
  [/^youtube$/, "YouTube"],
];
const PAID_MEDIUM = /^(cpc|ppc|paid|paidsearch|paid-search|paid_search|paidsocial|paid-social|paid_social|display|ads?|cpm|sem)$/;
const CLICK_IDS = [["gclid", "Google"], ["gbraid", "Google"], ["wbraid", "Google"], ["msclkid", "Bing"]];

const param = (params, name) => String(params?.get?.(name) || "").trim().toLowerCase();

// "Google", "Facebook" … when the visit came from a paid ad, "" when unknown, null when not paid.
export function adNetwork(params) {
  for (const [name, network] of CLICK_IDS) if (param(params, name)) return network;
  if (!PAID_MEDIUM.test(param(params, "utm_medium"))) return null;
  const source = param(params, "utm_source");
  const match = AD_NETWORKS.find(([pattern]) => pattern.test(source));
  return match ? match[1] : "";
}

export function quotePrefill(params) {
  const subject = SERVICE_TEXT[param(params, "svc")] || "my project";
  const network = adNetwork(params);
  if (network === null) return `Hi Rajeev, I'd like a free quote for ${subject}.`;
  return `Hi Rajeev, I saw your ${network ? `${network} ad` : "ad"} and I'd like a free quote for ${subject}.`;
}
