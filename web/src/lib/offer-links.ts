/**
 * The links of an offer to the sites that list it. Its addresses come from third parties: only
 * `https` ones become links.
 */

/** `href` when it is an `https` address, else null. */
export function safeHref(href: string | undefined): string | null {
  if (!href) return null;
  try {
    const url = new URL(href);
    return url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}

/** The site of an address as people write it: its host without "www.". */
export function siteName(href: string): string {
  return new URL(href).hostname.replace(/^www\./, "");
}

/**
 * One link per site, in the order of the sources: two sources can list the offer on the same site
 * (an aggregator's copy points to the site it took it from), which needs one button, not two.
 */
export function siteLinks(sources: string[], urlsBySource: Record<string, string>): { href: string; host: string }[] {
  const links = new Map<string, string>();
  for (const source of sources) {
    const href = safeHref(urlsBySource[source]);
    if (!href) continue;
    const host = siteName(href);
    if (!links.has(host)) links.set(host, href);
  }
  return [...links].map(([host, href]) => ({ href, host }));
}
