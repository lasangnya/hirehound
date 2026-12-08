/**
 * The popup: opens when the user clicks the extension's button. Reads the
 * current tab (activeTab: only this tab, only after this click), lets the
 * user correct the fields, saves the job, then shows the fit verdict.
 *
 * Everything from the page or the API is set with textContent: shown as
 * text, never parsed as HTML.
 */

import { ApiError, clipJob, loadSettings, streamVerdict, trimUrl, type Settings, type Verdict } from "./api.js";
import { extractJob, type Extracted } from "./extract.js";

const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T;

const status = $<HTMLParagraphElement>("status");
const form = $<HTMLFormElement>("form");
const fields = {
  title: $<HTMLInputElement>("title"),
  company: $<HTMLInputElement>("company"),
  location: $<HTMLInputElement>("location"),
};
const clipButton = $<HTMLButtonElement>("clip");

function say(message: string, kind: "muted" | "error" | "ok" = "muted"): void {
  status.textContent = message;
  status.className = kind;
  status.hidden = false;
}

$("open-settings").addEventListener("click", (event) => {
  event.preventDefault();
  void chrome.runtime.openOptionsPage();
});

async function readPage(): Promise<Extracted> {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id || !tab.url?.startsWith("http")) {
    throw new Error("Open a job ad in this tab first.");
  }
  // Runs extractJob inside the page; its result comes back as plain data
  const [injection] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: extractJob });
  if (!injection?.result) throw new Error("Couldn't read this page.");
  return injection.result as Extracted;
}

const FROM: Record<Extracted["from"], string> = {
  selection: "your selection",
  "json-ld": "the ad's structured data",
  linkedin: "the LinkedIn job panel",
  page: "the page's main content (select the ad's text first to clip just that)",
};

async function main(): Promise<void> {
  const settings = await loadSettings();
  if (!settings.token) {
    say("Add your API token in the settings first.", "error");
    return;
  }

  let page: Extracted;
  try {
    page = await readPage();
  } catch (error) {
    say(error instanceof Error ? error.message : String(error), "error");
    return;
  }

  fields.title.value = page.title;
  fields.company.value = page.company;
  fields.location.value = page.location;
  $("text-info").textContent = `${page.text.length.toLocaleString("en")} characters of ad text, from ${FROM[page.from]}.`;
  status.hidden = true;
  form.hidden = false;

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    void save(settings, page);
  });
}

async function save(settings: Settings, page: Extracted): Promise<void> {
  clipButton.disabled = true;
  say("Saving…");
  try {
    const saved = await clipJob(settings, {
      url: page.url,
      title: fields.title.value,
      company: fields.company.value,
      location: fields.location.value,
      text: page.text,
    });
    form.hidden = true;
    say(saved.created ? "Saved. Checking the fit…" : "Already saved: updated. Checking the fit…");
    const link = $<HTMLAnchorElement>("open-job");
    link.href = `${trimUrl(settings.webUrl)}/jobs/${saved.job_id}`;

    for await (const event of streamVerdict(settings, saved.job_id)) {
      if (event.event === "status") say(event.data.message);
      if (event.event === "verdict") show(event.data.verdict);
      if (event.event === "done") {
        const cost = Number(event.data.cost_usd);
        $("cost").textContent = cost > 0 ? `$${event.data.cost_usd}` : "cached";
      }
      if (event.event === "error") say(event.data.message, "error");
    }
  } catch (error) {
    clipButton.disabled = false;
    if (error instanceof ApiError && error.message.startsWith("no active CV")) {
      say("Saved, but there's no CV to compare with: import yours first.", "error");
    } else {
      say(error instanceof Error ? error.message : String(error), "error");
    }
  }
}

function show(verdict: Verdict): void {
  status.hidden = true;
  $("result").hidden = false;
  $("score").textContent = `Fit ${verdict.score}`;
  $("summary").textContent = verdict.summary;

  const lists = $("lists");
  lists.replaceChildren();
  const list = (heading: string, items: { text: string; must?: boolean }[]): void => {
    if (!items.length) return;
    const title = document.createElement("p");
    title.className = "small muted";
    title.textContent = heading;
    const ul = document.createElement("ul");
    for (const item of items.slice(0, 6)) {
      const li = document.createElement("li");
      li.textContent = item.text;
      if (item.must) {
        const badge = document.createElement("span");
        badge.className = "must";
        badge.textContent = " must-have";
        li.append(badge);
      }
      ul.append(li);
    }
    lists.append(title, ul);
  };
  list(
    "You match",
    verdict.matched.map((m) => ({ text: m.requirement })),
  );
  list(
    "Missing",
    verdict.missing.map((m) => ({ text: m.requirement, must: m.importance === "must" })),
  );
}

void main();
