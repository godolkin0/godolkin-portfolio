"""Buffer GraphQL client (https://api.buffer.com).

Every failure is classified, because the right reaction differs:
  transient     network blip, 5xx, Buffer's UnexpectedError -> retry with backoff
  rate_limited  429 -> wait Retry-After
  wait          queue or plan limit reached -> try again later, not a failure
  duplicate     Buffer says this post already exists -> reconcile, never re-post
  ambiguous     the request may have landed (timeout after sending) -> reconcile first
  auth          bad key or disconnected channel -> stop, tell the human
  permanent     invalid input -> stop, tell the human
"""
from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.request

ENDPOINT = "https://api.buffer.com"
TRANSIENT_TYPES = {"UnexpectedError", "RestProxyError"}
WAIT_TYPES = {"LimitReachedError", "PostLimitReachedError"}
AUTH_TYPES = {"UnauthorizedError", "ChannelRefreshRequired"}


class BufferError(Exception):
    def __init__(self, kind: str, message: str, retry_after: int | None = None):
        super().__init__(f"{kind}: {message}")
        self.kind, self.message, self.retry_after = kind, message, retry_after


POST_FIELDS = "id status text dueAt sentAt createdAt externalLink schedulingType channelId error { message }"


class Buffer:
    def __init__(self, api_key: str, endpoint: str = ENDPOINT, timeout: int = 45):
        self.key, self.endpoint, self.timeout = api_key, endpoint, timeout
        self.limits: dict[int, tuple[int, int]] = {}     # window seconds -> (remaining, quota)
        self.calls = 0

    # ------------------------------------------------------------- transport
    def gql(self, query: str, variables: dict | None = None, mutation: bool = False) -> dict:
        body = json.dumps({"query": query, "variables": variables or {}}).encode()
        req = urllib.request.Request(self.endpoint, data=body, method="POST", headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {self.key}",
            "User-Agent": "clip-engine/1.0"})
        self.calls += 1
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                self._read_limits(r.headers)
                payload = json.loads(r.read())
        except urllib.error.HTTPError as e:
            self._read_limits(e.headers)
            text = e.read().decode("utf-8", "replace")[:500]
            if e.code == 429:
                raise BufferError("rate_limited", text, int(e.headers.get("Retry-After") or 60))
            if e.code in (401, 403):
                raise BufferError("auth", f"HTTP {e.code}: {text}")
            if e.code >= 500:
                raise BufferError("ambiguous" if mutation else "transient", f"HTTP {e.code}: {text}")
            raise BufferError("permanent", f"HTTP {e.code}: {text}")
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            raise BufferError("ambiguous" if mutation else "transient", f"{type(e).__name__}: {e}")
        if payload.get("errors") and not payload.get("data"):
            msg = "; ".join(err.get("message", "") for err in payload["errors"])
            codes = {(err.get("extensions") or {}).get("code") for err in payload["errors"]}
            if codes & {"UNAUTHENTICATED", "FORBIDDEN", "UNAUTHORIZED"}:
                raise BufferError("auth", msg)
            if codes & {"INTERNAL_SERVER_ERROR", "SERVICE_UNAVAILABLE"}:
                raise BufferError("ambiguous" if mutation else "transient", msg)
            if codes & {"RATE_LIMITED", "TOO_MANY_REQUESTS"}:
                raise BufferError("rate_limited", msg, 60)
            raise BufferError("permanent", msg)
        return payload.get("data") or {}

    def _read_limits(self, headers) -> None:
        if headers is None:
            return
        live = headers.get_all("RateLimit") or []
        policy = headers.get_all("RateLimit-Policy") or []
        quotas = {}
        for p in policy:
            q, w = re.search(r";q=(\d+)", p), re.search(r";w=(\d+)", p)
            name = p.split(";")[0].strip()
            if q and w:
                quotas[name] = (int(w.group(1)), int(q.group(1)))
        for l in live:
            name = l.split(";")[0].strip()
            r = re.search(r";r=(\d+)", l)
            if r and name in quotas:
                window, quota = quotas[name]
                self.limits[window] = (int(r.group(1)), quota)

    def budget_low(self, reserve: float) -> bool:
        return any(quota and remaining / quota < reserve for remaining, quota in self.limits.values())

    # ------------------------------------------------------------- reads
    def organizations(self) -> list[dict]:
        return self.gql("query { account { organizations { id name } } }")["account"]["organizations"]

    def channels(self, org_id: str) -> list[dict]:
        q = """query($input: ChannelsInput!) { channels(input: $input) {
                 id name displayName service isDisconnected isLocked isQueuePaused timezone } }"""
        return self.gql(q, {"input": {"organizationId": org_id}})["channels"]

    def posts(self, org_id: str, channel_ids: list[str], since_iso: str, first: int = 100) -> list[dict]:
        q = f"""query($input: PostsInput!, $first: Int) {{ posts(input: $input, first: $first) {{
                  edges {{ node {{ {POST_FIELDS} }} }} }} }}"""
        data = self.gql(q, {"first": first, "input": {
            "organizationId": org_id, "filter": {"channelIds": channel_ids, "startDate": since_iso}}})
        return [e["node"] for e in data["posts"]["edges"]]

    def post(self, post_id: str) -> dict | None:
        q = f"query($input: PostInput!) {{ post(input: $input) {{ {POST_FIELDS} }} }}"
        try:
            return self.gql(q, {"input": {"id": post_id}}).get("post")
        except BufferError as e:
            if e.kind == "permanent" and "not found" in e.message.lower():
                return None
            raise

    # ------------------------------------------------------------- writes
    def create_post(self, post_input: dict) -> dict:
        q = f"""mutation($input: CreatePostInput!) {{ createPost(input: $input) {{
                  __typename
                  ... on PostActionSuccess {{ post {{ {POST_FIELDS} }} }}
                  ... on MutationError {{ message }} }} }}"""
        res = self.gql(q, {"input": post_input}, mutation=True)["createPost"]
        kind = res.get("__typename", "")
        if kind == "PostActionSuccess":
            return res["post"]
        msg = res.get("message", kind)
        if kind == "DuplicateError":
            raise BufferError("duplicate", msg)
        if kind in WAIT_TYPES:
            raise BufferError("wait", msg)
        if kind in TRANSIENT_TYPES:
            raise BufferError("ambiguous", msg)
        if kind in AUTH_TYPES:
            raise BufferError("auth", msg)
        raise BufferError("permanent", f"{kind}: {msg}")
