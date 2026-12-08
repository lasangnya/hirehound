# Hirehound clip (Chrome extension)

Saves the job ad you're reading to your Hirehound, then shows how well it fits
your CV. Works on LinkedIn and any careers page.

It reads a page only when you click its button, and only that page
(`activeTab`): no background crawling, no content scripts.

## Install (developer mode)

```sh
cd apps/extension
pnpm install
pnpm build            # writes dist/
```

1. Open `chrome://extensions`, turn on **Developer mode**.
2. **Load unpacked** and pick `apps/extension/dist`.
3. Open the extension's **Settings** (popup → Settings): API URL
   (`http://localhost:8000`), web app URL (`http://localhost:3000`) and the
   API token (`HIREHOUND_API_TOKEN` from the repo's `.env`). For a cloud API,
   Chrome asks once for permission to reach it.

After a change: `pnpm build`, then the reload button on the extension's card.

## Use

Open a job ad, click the extension, check title, company and location, then
**Clip and check fit**. Where the text comes from, best first:

1. text you selected (select the ad when a page has a lot around it),
2. the ad's JSON-LD `JobPosting` (most careers sites have it),
3. LinkedIn's job panel,
4. the page's main content.

Clipping the same ad again updates it. The fit verdict is one small-model call
(about $0.001), free when it's cached.

## Develop

`pnpm typecheck`, `pnpm test` (Vitest with happy-dom).
