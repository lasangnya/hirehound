import { afterEach, describe, expect, it } from "vitest";

import { extractJob } from "./extract";

const AD = "We build AI tools. Your profile: 3+ years with Python and TypeScript, Postgres. ".repeat(3);

function page(html: string): Document {
  document.body.innerHTML = html;
  return document;
}

afterEach(() => {
  document.head.innerHTML = "";
  document.body.innerHTML = "";
  document.getSelection()?.removeAllRanges();
});

describe("extractJob", () => {
  it("reads the JSON-LD JobPosting, its HTML as text", () => {
    const posting = {
      "@context": "https://schema.org",
      "@type": "JobPosting",
      title: "AI Engineer (m/w/d)",
      hiringOrganization: { "@type": "Organization", name: "ACME GmbH" },
      jobLocation: [{ address: { addressLocality: "Berlin" } }, { address: { addressLocality: "Munich" } }],
      description: "<p>About us</p><ul><li>Python</li><li>TypeScript</li></ul><img src=x onerror=alert(1)>",
    };
    const doc = page(`<h1>Careers</h1><script type="application/ld+json">${JSON.stringify(posting)}</script>`);

    const job = extractJob(doc, "https://jobs.acme.example/ai-engineer");

    expect(job).toMatchObject({
      title: "AI Engineer (m/w/d)",
      company: "ACME GmbH",
      location: "Berlin; Munich",
      from: "json-ld",
    });
    expect(job.text).toBe("About us\n\n- Python\n\n- TypeScript");
  });

  it("finds a JobPosting inside an @graph and skips broken JSON-LD", () => {
    const graph = { "@graph": [{ "@type": "WebPage" }, { "@type": ["JobPosting"], title: "Dev" }] };
    const doc = page(
      `<script type="application/ld+json">{broken</script>` +
        `<script type="application/ld+json">${JSON.stringify(graph)}</script><main>${AD}</main>`,
    );

    expect(extractJob(doc, "https://example.com/job").title).toBe("Dev");
  });

  it("reads LinkedIn's job panel", () => {
    const doc = page(`
      <h1>Jobs</h1>
      <div class="job-details-jobs-unified-top-card__job-title"><h1>Full Stack AI Engineer</h1></div>
      <div class="job-details-jobs-unified-top-card__company-name"><a>ACME</a></div>
      <div class="job-details-jobs-unified-top-card__primary-description-container">
        <span class="tvm__text">Berlin, Germany</span></div>
      <div id="job-details">${AD}</div>`);

    const job = extractJob(doc, "https://www.linkedin.com/jobs/search/?currentJobId=4012345678");

    expect(job).toMatchObject({
      title: "Full Stack AI Engineer",
      company: "ACME",
      location: "Berlin, Germany",
      from: "linkedin",
    });
    expect(job.text).toContain("3+ years with Python");
  });

  it("reads LinkedIn's signed-in page by what's visible, not its hashed class names", () => {
    document.head.innerHTML = `<title>(3) Systems Engineer (m/w/d) | ACME | LinkedIn</title>`;
    const doc = page(`
      <main class="k3ijv0">
        <div class="k3iayy"><p>38 results</p><p>Other job · Other company</p></div>
        <div class="k3ikfs">
          <a class="k3ikqe" aria-label="Company, ACME." href="/company/acme/">ACME</a>
          <p>Systems Engineer (m/w/d)</p>
          <p>Bremen, Germany · Reposted 4 days ago · Over 100 people clicked apply</p>
        </div>
        <div class="k3ikfs" componentkey="x">
          <div><h2>About the job</h2></div>
          <p>${AD}</p>
          <button>… more</button>
        </div>
        <div><h2>About the company</h2><p>Imprint</p></div>
      </main>`);

    const job = extractJob(doc, "https://www.linkedin.com/jobs/search-results/?currentJobId=4432603045&trk=x");

    expect(job).toMatchObject({
      url: "https://www.linkedin.com/jobs/view/4432603045/",
      title: "Systems Engineer (m/w/d)",
      company: "ACME",
      location: "Bremen, Germany",
      from: "linkedin",
    });
    expect(job.text).toMatch(/^We build AI tools/);
    expect(job.text).not.toMatch(/results|Imprint|more$/);
  });

  it("falls back to the main content, h1 and site name on any page", () => {
    document.head.innerHTML = `<title>Job</title><meta property="og:site_name" content="ACME Careers">`;
    const doc = page(`<nav>Menu</nav><h1>Backend Engineer</h1><main>${AD}</main><footer>Imprint</footer>`);

    const job = extractJob(doc, "https://www.acme.example/jobs/1");

    expect(job).toMatchObject({ title: "Backend Engineer", company: "ACME Careers", from: "page" });
    expect(job.text).not.toContain("Imprint");
  });

  it("uses the site's host as company when nothing names one", () => {
    const doc = page(`<h1>Dev</h1><main>${AD}</main>`);
    expect(extractJob(doc, "https://www.jobs.example.org/1").company).toBe("jobs.example.org");
  });

  it("prefers the text the user selected", () => {
    const doc = page(`<h1>Dev</h1><main><p id="ad">${AD}</p><p>Unrelated sidebar text</p></main>`);
    const range = document.createRange();
    range.selectNodeContents(document.getElementById("ad")!);
    document.getSelection()!.addRange(range);

    const job = extractJob(doc, "https://example.com/1");

    expect(job.from).toBe("selection");
    expect(job.text).not.toContain("sidebar");
  });
});
