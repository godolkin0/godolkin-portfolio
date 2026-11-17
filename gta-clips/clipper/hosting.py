"""act, part 3: put the FINISHED clip at an HTTPS URL Buffer can fetch.

Only rendered clips are uploaded, under an unguessable path. Raw recordings
never leave the machine. Buffer fetches the file at publish time, which can be
hours or days after the post is created, so the URL is verified on upload and
again before the post is due.
"""
from __future__ import annotations

import hashlib
import urllib.error
import urllib.request
from pathlib import Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):   # Buffer wants a direct file URL, not a redirect
        return None


_opener = urllib.request.build_opener(NoRedirect)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify_url(url: str, expected_size: int, expected_sha256: str | None = None,
               allow_http: bool = False, timeout: int = 30) -> tuple[bool, str]:
    """True only if the URL serves exactly our MP4, directly, over HTTPS."""
    if not url.startswith("https://") and not allow_http:
        return False, "not https"
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "clip-verifier/1.0"})
        with _opener.open(req, timeout=timeout) as r:
            if r.status != 200:
                return False, f"HEAD status {r.status}"
            ctype = r.headers.get("Content-Type", "")
            length = int(r.headers.get("Content-Length") or -1)
        if not ctype.startswith("video/mp4"):
            return False, f"content-type is {ctype!r}, expected video/mp4"
        if length != expected_size:
            return False, f"size {length} != {expected_size}"
        req = urllib.request.Request(url, headers={"Range": "bytes=0-65535", "User-Agent": "clip-verifier/1.0"})
        with _opener.open(req, timeout=timeout) as r:
            head = r.read(65536)
        if head[4:8] != b"ftyp":
            return False, "body is not an MP4"
        if expected_sha256:
            req = urllib.request.Request(url, headers={"User-Agent": "clip-verifier/1.0"})
            h = hashlib.sha256()
            with _opener.open(req, timeout=timeout * 4) as r:
                for block in iter(lambda: r.read(1 << 20), b""):
                    h.update(block)
            if h.hexdigest() != expected_sha256:
                return False, "downloaded bytes differ from the rendered file"
        return True, "ok"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:  # network, DNS, TLS
        return False, f"{type(e).__name__}: {e}"


class Host:
    """Cloudflare R2 through its S3 API. Absent unless configured."""

    def __init__(self, cfg):
        h = cfg["hosting"]
        self.backend = h.get("backend") or ""
        self.base = (h.get("public_base_url") or "").rstrip("/")
        self.prefix = (h.get("key_prefix") or "clips").strip("/")
        self.bucket = cfg.secret("R2_BUCKET")
        self.missing: list[str] = []
        if self.backend == "r2":
            for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"):
                if not cfg.secret(name):
                    self.missing.append(name)
            if not self.base:
                self.missing.append("hosting.public_base_url")
        self._cfg = cfg
        self._client = None

    @property
    def enabled(self) -> bool:
        return self.backend == "r2" and not self.missing

    def why_disabled(self) -> str:
        if self.backend != "r2":
            return 'hosting.backend is "" (clips render locally, nothing is uploaded)'
        return "missing " + ", ".join(self.missing)

    def client(self):
        if self._client is None:
            import boto3
            self._client = boto3.client(
                "s3", region_name="auto",
                endpoint_url=f"https://{self._cfg.secret('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
                aws_access_key_id=self._cfg.secret("R2_ACCESS_KEY_ID"),
                aws_secret_access_key=self._cfg.secret("R2_SECRET_ACCESS_KEY"))
        return self._client

    def key_for(self, token: str, clip_id: str) -> str:
        return f"{self.prefix}/{token}/{clip_id}.mp4"

    def url_for(self, key: str) -> str:
        return f"{self.base}/{key}"

    def upload(self, local: Path, key: str) -> str:
        self.client().upload_file(str(local), self.bucket, key, ExtraArgs={
            "ContentType": "video/mp4", "CacheControl": "public, max-age=604800"})
        return self.url_for(key)

    def delete(self, key: str) -> None:
        self.client().delete_object(Bucket=self.bucket, Key=key)
