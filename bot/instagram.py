"""Minimal client for the Instagram API with Instagram Login (graph.instagram.com)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

GRAPH = "https://graph.instagram.com"


class InstagramError(RuntimeError):
    pass


def clean_token(token: str) -> str:
    """Drop whitespace, newlines and quotes that often come along when pasting a token into a secret."""
    return "".join(token.split()).strip("'\"")


def describe_token(token: str) -> str:
    """Safe summary of a token for logs: its length and type prefix, never the token itself."""
    token = clean_token(token)
    kind = "ok, Instagram Login token" if token.startswith("IG") else (
        "WRONG: a Facebook token, this bot needs an Instagram Login token starting with IGAA"
        if token.startswith("EAA") else "WRONG: Instagram Login tokens start with IGAA")
    return f"{len(token)} characters, starts with {token[:4]!r} ({kind})"


class Instagram:
    def __init__(self, token: str, api_version: str = "v23.0"):
        self.token = clean_token(token)
        self.base = f"{GRAPH}/{api_version}"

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

    def me(self) -> dict:
        return self._call("GET", "me", fields="user_id,username")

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
            time.sleep(5)

    def publish_images(self, image_urls: list[str], caption: str) -> dict:
        """Publish one image or a carousel (2 to 10 images). Returns {id, permalink}."""
        user_id = str(self.me().get("user_id"))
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
        media_id = self._call("POST", f"{user_id}/media_publish", creation_id=container)["id"]
        try:
            permalink = self._call("GET", media_id, fields="permalink").get("permalink")
        except InstagramError:
            permalink = None
        return {"id": media_id, "permalink": permalink}


def refresh_token(token: str) -> dict:
    """Refresh a long-lived token (must be at least 24h old). Returns {access_token, expires_in}."""
    query = urllib.parse.urlencode({"grant_type": "ig_refresh_token", "access_token": clean_token(token)})
    try:
        with urllib.request.urlopen(f"{GRAPH}/refresh_access_token?{query}", timeout=60) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise InstagramError(f"Token refresh failed: HTTP {exc.code}: {exc.read().decode(errors='replace')[:500]}") from None
