"""Minimal client for the Instagram API (content publishing).

Two kinds of token work, told apart by their prefix:
  IGAA...  Instagram API with Instagram Login: graph.instagram.com, /me is the Instagram account,
           60-day token renewed with ig_refresh_token.
  EAA...   Instagram API with Unified Login ("accesso unificato", the default for new Meta apps):
           graph.facebook.com, the token belongs to a business system user and the Instagram account
           comes from /me/assigned_instagram_accounts. Its expiry is set in the app's login configuration.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

INSTAGRAM_GRAPH = "https://graph.instagram.com"
FACEBOOK_GRAPH = "https://graph.facebook.com"


class InstagramError(RuntimeError):
    pass


def clean_token(token: str) -> str:
    """Drop whitespace, newlines and quotes that often come along when pasting a token into a secret."""
    return "".join(token.split()).strip("'\"")


def token_kind(token: str) -> str:
    """'instagram' (IGAA..., Instagram Login), 'unified' (EAA..., Unified Login) or 'unknown'."""
    token = clean_token(token)
    if token.startswith("IG"):
        return "instagram"
    if token.startswith("EAA"):
        return "unified"
    return "unknown"


def describe_token(token: str) -> str:
    """Safe summary of a token for logs: its length and type prefix, never the token itself."""
    token = clean_token(token)
    kind = {
        "instagram": "Instagram Login token",
        "unified": "Meta token, Instagram API with Unified Login",
        "unknown": "WRONG: not an access token, they start with IGAA or EAA",
    }[token_kind(token)]
    return f"{len(token)} characters, starts with {token[:4]!r} ({kind})"


class Instagram:
    def __init__(self, token: str, api_version: str = "v27.0", account: Optional[str] = None):
        self.token = clean_token(token)
        self.kind = token_kind(self.token)
        host = INSTAGRAM_GRAPH if self.kind == "instagram" else FACEBOOK_GRAPH
        self.base = f"{host}/{api_version}"
        self.wanted_account = (account or "").lstrip("@").lower() or None
        self._account: Optional[dict] = None

    def _call(self, method: str, path: str, **params) -> dict:
        params["access_token"] = self.token
        data = urllib.parse.urlencode(params).encode()
        url = f"{self.base}/{path}"
        if method == "GET":
            req = urllib.request.Request(f"{url}?{data.decode()}")
        else:
            req = urllib.request.Request(url, data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")
            try:
                err = json.loads(body).get("error", {})
                msg = f"{err.get('message')} (code {err.get('code')}, subcode {err.get('error_subcode')})"
            except ValueError:
                msg = body[:500]
            if "code 190" in msg:
                msg += f". Token in use: {describe_token(self.token)}"
            raise InstagramError(f"{method} {path} failed: HTTP {exc.code}: {msg}") from None

    def account(self) -> dict:
        """The Instagram account to publish to: {'id', 'username'}."""
        if self._account:
            return self._account
        if self.kind == "instagram":
            me = self._call("GET", "me", fields="user_id,username")
            accounts = [{"id": str(me.get("user_id")), "username": me.get("username")}]
        else:
            data = self._call("GET", "me/assigned_instagram_accounts", fields="id,username").get("data", [])
            accounts = [{"id": str(a["id"]), "username": a.get("username")} for a in data]
        if self.wanted_account:
            accounts = [a for a in accounts if (a["username"] or "").lower() == self.wanted_account] or accounts
        if not accounts:
            raise InstagramError(
                "The token reaches no Instagram account: add the account to the app's login configuration "
                "(Instagram > API setup with Unified login) and generate the token again."
            )
        if len(accounts) > 1:
            names = ", ".join(f"@{a['username']}" for a in accounts)
            raise InstagramError(f"The token reaches several accounts ({names}): set [instagram] account in config.toml")
        self._account = accounts[0]
        return self._account

    def publishing_limit(self) -> dict:
        """Posts published through the API in the last 24 hours, and the limit. Needs the publish permission."""
        data = self._call("GET", f"{self.account()['id']}/content_publishing_limit", fields="quota_usage,config")
        return (data.get("data") or [{}])[0]

    def token_info(self) -> dict:
        """Expiry and scopes of a Unified Login token (debug_token); {} if Meta does not say."""
        try:
            return self._call("GET", "debug_token", input_token=self.token).get("data", {})
        except InstagramError:
            return {}

    def _create(self, user_id: str, retries: int = 3, **params) -> str:
        for attempt in range(1, retries + 1):
            try:
                return self._call("POST", f"{user_id}/media", **params)["id"]
            except InstagramError:
                if attempt == retries:
                    raise
                time.sleep(15 * attempt)
        raise AssertionError("unreachable")

    def wait_ready(self, container_id: str, timeout: int = 300) -> None:
        deadline = time.time() + timeout
        while True:
            info = self._call("GET", container_id, fields="status_code,status")
            status = info.get("status_code")
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise InstagramError(f"Container {container_id} {status}: {info.get('status')}")
            if time.time() > deadline:
                raise InstagramError(f"Container {container_id} not ready after {timeout}s ({status})")
            time.sleep(10 if timeout > 300 else 5)

    def publish_images(self, image_urls: list[str], caption: str) -> dict:
        """Publish one image or a carousel (2 to 10 images). Returns {id, permalink}."""
        user_id = self.account()["id"]
        if len(image_urls) == 1:
            container = self._create(user_id, image_url=image_urls[0], caption=caption)
        else:
            children = []
            for url in image_urls:
                child = self._create(user_id, image_url=url, is_carousel_item="true")
                children.append(child)
            for child in children:
                self.wait_ready(child)
            container = self._create(user_id, media_type="CAROUSEL", children=",".join(children), caption=caption)
        self.wait_ready(container)
        return self._publish(user_id, container)

    def publish_reel(self, video_url: str, caption: str, cover_url: Optional[str] = None,
                     publish: bool = True) -> dict:
        """Publish a reel (mp4 at a public URL), also shown in the feed. Instagram downloads and
        processes the video first, which can take a few minutes. With publish=False it stops once the
        video is processed (a check that Instagram accepts it) and returns {id: container id}."""
        user_id = self.account()["id"]
        params = {"media_type": "REELS", "video_url": video_url, "caption": caption, "share_to_feed": "true"}
        if cover_url:
            params["cover_url"] = cover_url
        container = self._create(user_id, **params)
        self.wait_ready(container, timeout=900)
        if not publish:
            return {"id": container, "permalink": None}
        return self._publish(user_id, container)

    def publish_story(self, image_url: Optional[str] = None, video_url: Optional[str] = None) -> dict:
        """Publish a story: one JPEG (9:16) or one video (3 to 60 s). Stories take no caption or link.
        Returns {id, permalink}."""
        user_id = self.account()["id"]
        params = {"media_type": "STORIES", **({"video_url": video_url} if video_url else {"image_url": image_url})}
        container = self._create(user_id, **params)
        self.wait_ready(container, timeout=900 if video_url else 300)
        return self._publish(user_id, container)

    def _publish(self, user_id: str, container: str) -> dict:
        media_id = self._call("POST", f"{user_id}/media_publish", creation_id=container)["id"]
        try:
            permalink = self._call("GET", media_id, fields="permalink").get("permalink")
        except InstagramError:
            permalink = None
        return {"id": media_id, "permalink": permalink}


def refresh_token(token: str) -> dict:
    """Refresh a long-lived Instagram Login token (IGAA..., at least 24h old). Returns {access_token, expires_in}."""
    query = urllib.parse.urlencode({"grant_type": "ig_refresh_token", "access_token": clean_token(token)})
    try:
        with urllib.request.urlopen(f"{INSTAGRAM_GRAPH}/refresh_access_token?{query}", timeout=60) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise InstagramError(f"Token refresh failed: HTTP {exc.code}: {exc.read().decode(errors='replace')[:500]}") from None
