# LinkedIn job alerts from Gmail (read-only)

Hirehound reads the LinkedIn job alert emails in **one Gmail label** and lists their jobs as *leads* on the Matches page. An alert has no ad text, and Hirehound never fetches LinkedIn pages. So you open a lead on LinkedIn and clip it with the extension, and then it gets a fit verdict like any other job.

Access is **read-only** (`gmail.readonly`): Hirehound can't send, change or delete mail. It lists only the label you choose. This takes about 15 minutes, once.

## 1. A Google Cloud project with the Gmail API

1. Open https://console.cloud.google.com, create a project (e.g. "hirehound") and select it.
2. **APIs & Services → Library**, search "Gmail API", and click **Enable**.

## 2. The consent screen (Google Auth Platform)

1. **Google Auth Platform → Branding**: set the app name ("Hirehound"), and your email as the support and developer contact.
2. **Audience**: choose **External** and add your own Gmail address as a test user.
3. **Data Access → Add or remove scopes**: add `https://www.googleapis.com/auth/gmail.readonly`.

**About "Testing" vs "In production":** while the app is in *Testing*, Google lets a refresh token live for only **7 days**, so the fetch would stop working each week. For a personal tool you can click **Publish app** under Audience. It is then "In production" but unverified: when you sign in, Google warns that the app isn't verified, and you continue with *Advanced → Go to Hirehound (unsafe)*. That warning is about Google not having reviewed the app; it's your own app, reading your own mail. If you'd rather not publish, stay in Testing and run step 5 again when the token expires (the fetch log says so).

## 3. An OAuth client for a desktop app

**Google Auth Platform → Clients → Create client**, type **Desktop app**. Copy its client ID and client secret into the repo's `.env`:

```
HIREHOUND_GMAIL_CLIENT_ID=1234-abc.apps.googleusercontent.com
HIREHOUND_GMAIL_CLIENT_SECRET=GOCSPX-...
```

`.env` is gitignored: never commit these.

## 4. A label for the alerts

In Gmail: **Settings → Filters and blocked addresses → Create a new filter**, From `jobalerts-noreply@linkedin.com`, then **Apply the label** (a new one, e.g. `LinkedIn job alerts`). Tick "Also apply filter to matching conversations" to label the alerts you already have. Then:

```
HIREHOUND_GMAIL_LABEL=LinkedIn job alerts
```

## 5. Allow access, once

```
cd apps/api
uv run python -m api.sources.gmail_auth
```

Your browser opens Google's consent page. Sign in, and allow read-only access. The terminal then prints a line to add to `.env`:

```
HIREHOUND_GMAIL_REFRESH_TOKEN=1//...
```

Treat it like a password: it opens your mail for reading.

## 6. Fetch

```
uv run python -m api.sources.fetch
```

The log shows a `linkedin_email` line: alerts read, new leads, failed (an email in the label with no jobs found in it). The daily worker does the same from now on. Settings: `HIREHOUND_GMAIL_DAYS` (default 7, how far back to look) and `HIREHOUND_GMAIL_MAX_MESSAGES` (default 50).

## Turning it off

- Remove the four `HIREHOUND_GMAIL_*` lines from `.env`: the fetch skips Gmail.
- Revoke the access at https://myaccount.google.com/permissions (Hirehound): the refresh token stops working at once.
