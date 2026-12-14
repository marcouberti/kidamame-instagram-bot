"""Minimal client for publishing to a Facebook Page (Graph API), with a Page access token.

It uploads the files rendered for Instagram (out/*.jpg, out/reel.mp4) directly, so it does not depend on
the public URLs of the media branch (Facebook only fetches URLs that its crawler is allowed to read).

  Carousel  each image is uploaded as an unpublished photo, then one feed post attaches them all.
  Reel      /{page}/video_reels: start, upload the mp4 to rupload.facebook.com, finish with
            video_state=PUBLISHED, then wait until Facebook has processed and published it.
  Story     an unpublished photo, then /{page}/photo_stories; or /{page}/video_stories like a reel.
            A story needs its own upload: media already used in a post cannot be reused.

The token needs pages_show_list, pages_read_engagement and pages_manage_posts.
"""

from __future__ import annotations

import json
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Optional

from .instagram import clean_token

GRAPH = "https://graph.facebook.com"
RUPLOAD = "https://rupload.facebook.com/video-upload"
NEEDED_SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts")


class FacebookError(RuntimeError):
    pass


def describe_token(token: str) -> str:
    """Safe summary of a token for logs: its length and first 4 characters, never the token itself."""
    token = clean_token(token)
    ok = "" if token.startswith("EAA") else " (WRONG: not an access token, they start with EAA)"
    return f"{len(token)} characters, starts with {token[:4]!r}{ok}"


def _multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, path in files.items():
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        head = (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{path.name}"\r\n'
                f"Content-Type: {mime}\r\n\r\n").encode()
        parts.append(head + path.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class Facebook:
    def __init__(self, token: str, api_version: str = "v27.0"):
        self.token = clean_token(token)
        self.api_version = api_version
        self.base = f"{GRAPH}/{api_version}"
        self._page: Optional[dict] = None

    def _send(self, req: urllib.request.Request, what: str, timeout: int = 120) -> dict:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")
            try:
                err = json.loads(body).get("error", {})
                msg = f"{err.get('message')} (code {err.get('code')}, subcode {err.get('error_subcode')})"
            except ValueError:
                msg = body[:500]
            if "code 190" in msg:
                msg += f". Token in use: {describe_token(self.token)}"
            raise FacebookError(f"{what} failed: HTTP {exc.code}: {msg}") from None

    def _call(self, method: str, path: str, files: Optional[dict] = None, **params) -> dict:
        params["access_token"] = self.token
        url = f"{self.base}/{path}"
        if method == "GET":
            req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}")
        elif files:
            body, ctype = _multipart(params, files)
            req = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": ctype})
        else:
            req = urllib.request.Request(url, data=urllib.parse.urlencode(params).encode(), method=method)
        return self._send(req, f"{method} {path}")

    def page(self) -> dict:
        """The Page the token belongs to: {'id', 'name'}. Fails if the token is not a Page token."""
        if self._page:
            return self._page
        info = self.token_info()
        if info and info.get("type") != "PAGE":
            raise FacebookError(
                f"This is a {info.get('type', '?')} token, not a Page token: get the Page's token from "
                "GET /me/accounts with a long-lived user token (see README)."
            )
        me = self._call("GET", "me", fields="id,name")
        self._page = {"id": str(me["id"]), "name": me.get("name")}
        return self._page

    def token_info(self) -> dict:
        """Type, expiry and scopes of the token (debug_token); {} if Meta does not say."""
        try:
            return self._call("GET", "debug_token", input_token=self.token).get("data", {})
        except FacebookError:
            return {}

    def _permalink(self, object_id: str) -> Optional[str]:
        try:
            return self._call("GET", object_id, fields="permalink_url").get("permalink_url")
        except FacebookError:
            return None

    def publish_photos(self, images: list[Path], message: str) -> dict:
        """One feed post with all the images. Returns {id, permalink}."""
        page_id = self.page()["id"]
        photo_ids = []
        for path in images:
            photo = self._call("POST", f"{page_id}/photos", files={"source": path}, published="false")
            photo_ids.append(photo["id"])
        attached = {f"attached_media[{n}]": json.dumps({"media_fbid": pid}) for n, pid in enumerate(photo_ids)}
        post_id = self._call("POST", f"{page_id}/feed", message=message, **attached)["id"]
        return {"id": post_id, "permalink": self._permalink(post_id) or f"https://www.facebook.com/{post_id}"}

    def _upload_video(self, edge: str, video: Path) -> str:
        """Start an upload session on /{page}/{edge}, send the file, return the video id."""
        page_id = self.page()["id"]
        start = self._call("POST", f"{page_id}/{edge}", upload_phase="start")
        video_id = str(start["video_id"])
        data = video.read_bytes()
        req = urllib.request.Request(
            start.get("upload_url") or f"{RUPLOAD}/{self.api_version}/{video_id}",
            data=data,
            method="POST",
            headers={"Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(data)),
                     "Content-Type": "application/octet-stream"},
        )
        self._send(req, f"Upload of {video.name}", timeout=600)
        return video_id

    def publish_story(self, path: Path) -> dict:
        """Publish a Page story from a local JPEG or mp4 (9:16, video 3 to 60 s). Returns {id, permalink}."""
        page_id = self.page()["id"]
        if path.suffix.lower() in (".mp4", ".mov"):
            video_id = self._upload_video("video_stories", path)
            result = self._call("POST", f"{page_id}/video_stories", upload_phase="finish", video_id=video_id)
        else:
            photo = self._call("POST", f"{page_id}/photos", files={"source": path}, published="false")
            result = self._call("POST", f"{page_id}/photo_stories", photo_id=photo["id"])
        if not result.get("success", True):
            raise FacebookError(f"Story not published: {json.dumps(result)[:300]}")
        post_id = str(result.get("post_id") or "")
        return {"id": post_id, "permalink": f"https://www.facebook.com/{post_id}" if post_id else None}

    def video_status(self, video_id: str) -> dict:
        return self._call("GET", video_id, fields="status").get("status", {})

    def publish_reel(self, video: Path, description: str, cover: Optional[Path] = None,
                     timeout: int = 900) -> dict:
        """Publish a reel from a local mp4 (9:16, 3 to 90 s). Returns {id, permalink}."""
        page_id = self.page()["id"]
        video_id = self._upload_video("video_reels", video)

        if cover:  # optional: the reel's cover; Facebook picks a frame if this fails
            try:
                self._call("POST", f"{video_id}/thumbnails", files={"source": cover}, is_preferred="true")
            except FacebookError as exc:
                print(f"Facebook cover not set ({exc}), Facebook will pick a frame")

        self._call("POST", f"{page_id}/video_reels", upload_phase="finish", video_id=video_id,
                   video_state="PUBLISHED", description=description)

        deadline = time.time() + timeout
        while True:
            status = self.video_status(video_id)
            phases = {k: (status.get(k) or {}).get("status") for k in
                      ("uploading_phase", "processing_phase", "publishing_phase")}
            if "error" in phases.values() or status.get("video_status") in ("error", "upload_failed", "expired"):
                raise FacebookError(f"Reel {video_id} failed: {json.dumps(status)[:800]}")
            publishing = status.get("publishing_phase") or {}
            if publishing.get("status") == "complete" or publishing.get("status") == "completed" \
                    or publishing.get("publish_status") == "published":
                break
            if time.time() > deadline:
                raise FacebookError(f"Reel {video_id} not published after {timeout}s: {json.dumps(status)[:800]}")
            time.sleep(10)
        return {"id": video_id, "permalink": f"https://www.facebook.com/reel/{video_id}"}
