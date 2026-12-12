"""Synthetic LinkedIn job alert emails (made-up jobs and companies), in the two
card layouts alerts have used, plus a fake Gmail API serving them."""

import base64
from typing import Any

import httpx2

TRACKING = "?trackingId=abc%3D%3D&refId=xyz&lipi=urn%3Ali%3Apage%3Aemail"

# A linked image and a linked title, then company · location and a note
SEPARATE_LINKS = f"""<html><head><style>.x {{ color: red }}</style></head><body>
<table><tr><td>Your job alert for <b>android developer</b> in Berlin</td></tr>
<tr><td>
  <a href="https://www.linkedin.com/comm/jobs/view/4100000001/{TRACKING}"><img alt=""></a>
  <a href="https://www.linkedin.com/comm/jobs/view/4100000001/{TRACKING}">Android Engineer</a>
  <p>Example Mobility GmbH · Berlin, Germany (Hybrid)</p>
  <p>Actively recruiting</p>
</td></tr>
<tr><td>
  <a href="https://www.linkedin.com/comm/jobs/view/4100000002/{TRACKING}">Senior Kotlin Developer</a>
  <p>Beispiel AG · München, Bayern, Deutschland (Remote)</p>
</td></tr>
<tr><td><a href="https://www.linkedin.com/comm/jobs/search/?keywords=android">See all jobs</a></td></tr>
<tr><td>You are receiving Job Alert emails. <a href="https://www.linkedin.com/comm/psettings/">Unsubscribe</a></td></tr>
</table></body></html>"""  # noqa: E501

# The whole card inside one link; company and location on their own lines
WHOLE_CARD = f"""<html><body>
<a href="https://www.linkedin.com/comm/jobs/view/4100000003/{TRACKING}">
  <table><tr><td><h3>Mobile Engineer (Kotlin Multiplatform)</h3></td></tr>
  <tr><td><p>Sample Health</p></td></tr>
  <tr><td><p>Hamburg, Germany</p></td></tr></table>
</a>
<a href="https://www.linkedin.com/comm/jobs/view/4100000003/{TRACKING}">View job</a>
<p>LinkedIn Corporation, 1000 W Maude Ave, Sunnyvale</p>
</body></html>"""

NOT_AN_ALERT = "<html><body><p>Your weekly digest: nothing new.</p></body></html>"


def message(id: str, html: str, received_ms: int = 1765440000000) -> dict[str, Any]:
    """A Gmail message as format=full returns it: multipart, HTML in base64url."""
    data = base64.urlsafe_b64encode(html.encode()).decode().rstrip("=")
    return {
        "id": id,
        "internalDate": str(received_ms),
        "payload": {
            "mimeType": "multipart/alternative",
            "parts": [
                {"mimeType": "text/plain", "body": {"data": "dGV4dA"}},
                {"mimeType": "text/html", "body": {"data": data}},
            ],
        },
    }


def fake_gmail(
    messages: dict[str, str], label: str = "LinkedIn job alerts", token_status: int = 200
) -> tuple[Any, list[httpx2.Request]]:
    """A handler for httpx2.MockTransport serving Google's token endpoint and the
    Gmail API for `messages` ({id: html}); and the list of requests it got."""
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        path = request.url.path
        if request.url.host == "oauth2.googleapis.com":
            if token_status != 200:
                return httpx2.Response(token_status, json={"error": "invalid_grant"})
            return httpx2.Response(200, json={"access_token": "ya29.test", "expires_in": 3599})
        if request.headers.get("Authorization") != "Bearer ya29.test":
            return httpx2.Response(401, json={})
        if path.endswith("/labels"):
            labels = [{"id": "INBOX", "name": "INBOX"}, {"id": "Label_7", "name": label}]
            return httpx2.Response(200, json={"labels": labels})
        if path.endswith("/messages"):
            ids = list(messages)
            page = ids[1:] if request.url.params.get("pageToken") else ids[:1]
            body: dict[str, Any] = {"messages": [{"id": i} for i in page]}
            if not request.url.params.get("pageToken") and len(ids) > 1:
                body["nextPageToken"] = "p2"  # two pages, to test paging
            return httpx2.Response(200, json=body)
        message_id = path.rsplit("/", 1)[-1]
        return httpx2.Response(200, json=message(message_id, messages[message_id]))

    return handler, requests
