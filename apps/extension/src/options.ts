/**
 * Settings: where the API and web app are, and the API token.
 *
 * localhost is allowed in the manifest. Any other API (the cloud deploy) needs
 * permission for its origin, asked for here when saving: Chrome shows the
 * user a prompt, and the extension can reach only the origins they allowed.
 */

import { ApiError, checkConnection, loadSettings, saveSettings, trimUrl, type Settings } from "./api.js";

const form = document.getElementById("form") as HTMLFormElement;
const status = document.getElementById("status") as HTMLParagraphElement;
const input = (id: keyof Settings) => document.getElementById(id) as HTMLInputElement;

function say(message: string, kind: "muted" | "error" | "ok"): void {
  status.textContent = message;
  status.className = `small ${kind}`;
}

async function allowed(apiUrl: string): Promise<boolean> {
  const origins = [`${new URL(apiUrl).origin}/*`];
  if (await chrome.permissions.contains({ origins })) return true;
  // Must run from the click (a user gesture), or Chrome refuses to ask
  return chrome.permissions.request({ origins });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const settings: Settings = {
    apiUrl: trimUrl(input("apiUrl").value),
    webUrl: trimUrl(input("webUrl").value),
    token: input("token").value.trim(),
  };
  if (!(await allowed(settings.apiUrl))) {
    say("Without permission for this URL the extension can't reach the API.", "error");
    return;
  }
  await saveSettings(settings);
  say("Saved. Checking…", "muted");
  try {
    await checkConnection(settings);
    say("Saved. The API answers and accepts the token.", "ok");
  } catch (error) {
    say(`Saved, but: ${error instanceof ApiError ? error.message : String(error)}`, "error");
  }
});

void loadSettings().then((settings) => {
  input("apiUrl").value = settings.apiUrl;
  input("webUrl").value = settings.webUrl;
  input("token").value = settings.token;
});
