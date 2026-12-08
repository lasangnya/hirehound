/** What the popup gets from the page, for the user to check before saving. */
export interface Extracted {
  url: string;
  title: string;
  company: string;
  location: string;
  text: string;
  from: "selection" | "json-ld" | "linkedin" | "page"; // where the text came from
}

/**
 * Reads the job ad from the page the user is on. Runs IN that page, injected
 * by chrome.scripting.executeScript when the user clicks the extension:
 * Chrome sends this function's source code, so it must be self-contained (no
 * imports, nothing from outside it). The defaults are the page's own.
 *
 * Best source first: text the user selected; the JSON-LD JobPosting most
 * careers sites embed for Google Jobs; LinkedIn's job panel; the main content.
 * Page content is untrusted: it's read as text only, never run or rendered.
 */
export function extractJob(doc: Document = document, url: string = location.href): Extracted {
  const MAX_TEXT = 50_000;
  const MIN_SELECTION = 200;

  const clean = (text: string | null | undefined): string =>
    (text ?? "")
      .replace(/ /g, " ")
      .replace(/[ \t]+\n/g, "\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();

  const textOf = (el: Element | null): string => {
    if (!el) return "";
    // innerText keeps the line breaks the reader sees; textContent is the fallback
    const visible = (el as HTMLElement).innerText;
    return clean(visible && visible.trim() ? visible : el.textContent);
  };

  const first = (selectors: string[]): Element | null => {
    for (const selector of selectors) {
      const el = doc.querySelector(selector);
      if (el && textOf(el)) return el;
    }
    return null;
  };

  /** HTML from JSON-LD as text, parsed in an inert document: nothing loads or runs. */
  const htmlToText = (html: string): string => {
    const body = new DOMParser().parseFromString(html, "text/html").body;
    const blocks = new Set(["P", "DIV", "BR", "LI", "UL", "OL", "H1", "H2", "H3", "H4", "H5", "H6", "TR", "SECTION"]);
    let out = "";
    const walk = (node: Node): void => {
      if (node.nodeType === Node.TEXT_NODE) {
        out += node.textContent ?? "";
        return;
      }
      const tag = (node as Element).tagName;
      if (tag === "SCRIPT" || tag === "STYLE") return;
      if (tag === "LI") out += "\n- ";
      else if (blocks.has(tag)) out += "\n";
      node.childNodes.forEach(walk);
      if (blocks.has(tag)) out += "\n";
    };
    walk(body);
    return clean(out.replace(/[ \t]{2,}/g, " "));
  };

  type Json = Record<string, unknown>;
  const asList = (value: unknown): unknown[] => (Array.isArray(value) ? value : value ? [value] : []);
  const nameOf = (value: unknown): string =>
    typeof value === "string" ? value : typeof (value as Json)?.name === "string" ? ((value as Json).name as string) : "";

  const jobPosting = (): Json | null => {
    for (const script of doc.querySelectorAll('script[type="application/ld+json"]')) {
      let data: unknown;
      try {
        data = JSON.parse(script.textContent ?? "");
      } catch {
        continue; // broken JSON-LD is common: skip it
      }
      const items = asList(data).flatMap((item) => [item, ...asList((item as Json)?.["@graph"])]);
      const found = items.find((item) => asList((item as Json)?.["@type"]).includes("JobPosting"));
      if (found) return found as Json;
    }
    return null;
  };

  const placeOf = (posting: Json): string =>
    asList(posting.jobLocation)
      .map((place) => {
        const address = (place as Json)?.address as Json | undefined;
        return typeof address?.addressLocality === "string" ? address.addressLocality : nameOf(place);
      })
      .filter(Boolean)
      .join("; ");

  // 1. The main content of any page
  const result: Extracted = {
    url,
    title: textOf(doc.querySelector("h1")) || clean(doc.title),
    company:
      doc.querySelector('meta[property="og:site_name"]')?.getAttribute("content")?.trim() ||
      new URL(url).hostname.replace(/^www\./, ""),
    location: "",
    text: textOf(doc.querySelector("main, [role=main], article") ?? doc.body),
    from: "page",
  };

  // 2. LinkedIn's job panel (on a job page or the panel beside a search list)
  if (/(^|\.)linkedin\.com$/.test(new URL(url).hostname)) {
    // One URL per job, whichever view it was clipped from, so a second clip
    // updates the first; also drops LinkedIn's tracking parameters.
    const jobId =
      new URL(url).searchParams.get("currentJobId") ?? /\/jobs\/view\/(?:[^/?]*-)?(\d+)/.exec(url)?.[1];
    if (jobId && /^\d+$/.test(jobId)) result.url = `https://www.linkedin.com/jobs/view/${jobId}/`;

    // The signed-in page (2026) has no ids, no h1 and class names that are
    // build hashes, so it's read by what the user sees: the tab title
    // "Title | Company | LinkedIn", the company link's label, the top card's
    // "place · posted …" line and the section under "About the job".
    const parts = clean(doc.title).replace(/^\(\d+\+?\)\s*/, "").split(" | ");
    if (parts.length >= 3 && parts[parts.length - 1] === "LinkedIn") {
      result.title = parts.slice(0, -2).join(" | ");
      result.company = parts[parts.length - 2] ?? "";
    }
    const companyLink = doc.querySelector('a[aria-label^="Company, "]');
    if (companyLink && parts.length < 3) {
      result.company = clean(companyLink.getAttribute("aria-label")?.replace(/^Company, /, "").replace(/\.$/, ""));
    }
    // The top card is the company link's nearest ancestor with a "·" line
    const placeLine = (el: Element | null): string | undefined =>
      textOf(el)
        .split("\n")
        .find((line) => line.includes(" · "));
    let card: Element | null = companyLink;
    for (let up = 0; card && up < 8 && !placeLine(card); up++) card = card.parentElement;
    const shown = card ? placeLine(card) : undefined;
    if (shown) result.location = clean(shown.split(" · ")[0]);

    const heading = [...doc.querySelectorAll("h2")].find((h) => /^about the job$/i.test(clean(h.textContent)));
    let section: Element | null = heading ?? null;
    while (section && section.parentElement && textOf(section).length < 100) section = section.parentElement;
    if (heading && section && section !== doc.body) {
      result.text = textOf(section)
        .replace(/^about the job\s*/i, "")
        .replace(/\s*… ?(more|mehr)$/i, "");
      result.from = "linkedin";
    }

    // The older page (still served when signed out)
    const title = first([
      ".job-details-jobs-unified-top-card__job-title",
      ".jobs-unified-top-card__job-title",
      ".top-card-layout__title",
    ]);
    const company = first([
      ".job-details-jobs-unified-top-card__company-name",
      ".jobs-unified-top-card__company-name",
      ".topcard__org-name-link",
    ]);
    const place = first([
      ".job-details-jobs-unified-top-card__primary-description-container .tvm__text",
      ".job-details-jobs-unified-top-card__bullet",
      ".topcard__flavor--bullet",
    ]);
    const text = first([
      "#job-details",
      ".jobs-description__content",
      ".jobs-description-content__text",
      ".show-more-less-html__markup",
    ]);
    if (title) result.title = textOf(title);
    if (company) result.company = textOf(company);
    if (place) result.location = textOf(place);
    if (text) {
      result.text = textOf(text);
      result.from = "linkedin";
    }
  }

  // 3. JSON-LD JobPosting: structured, the most reliable when it's there
  const posting = jobPosting();
  if (posting) {
    if (typeof posting.title === "string") result.title = clean(posting.title);
    const company = nameOf(posting.hiringOrganization);
    if (company) result.company = clean(company);
    const place = placeOf(posting);
    if (place) result.location = clean(place);
    if (typeof posting.description === "string") {
      const text = htmlToText(posting.description);
      if (text) {
        result.text = text;
        result.from = "json-ld";
      }
    }
  }

  // 4. Text the user selected wins: the way to clip a page nothing else reads well
  const selected = clean(doc.getSelection?.()?.toString());
  if (selected.length >= MIN_SELECTION) {
    result.text = selected;
    result.from = "selection";
  }

  result.text = result.text.slice(0, MAX_TEXT);
  return result;
}
