"""Live updates over Server-Sent Events (SSE).

How it works
- A browser opens ONE long-lived HTTP request (EventSource) and the server
  writes small text messages into it whenever something changes.
- Every open stream asks the provider for fresh data every few seconds, but
  the provider's TTL cache answers those calls. So 1 viewer or 100 viewers cost
  the football-data.org API the same: about 1 request per minute per match list.
- The stream sends "snapshot" (full data) on connect, "update" (full data plus
  a short list of what changed, e.g. a goal) whenever the data changes, and a
  comment line every 20 s as a heartbeat so proxies do not close the idle
  connection. EventSource reconnects by itself if the connection drops.
"""
import asyncio
import json
import time
from collections.abc import Awaitable, Callable

INTERVAL = 5.0  # seconds between checks (cheap: answered from the cache)
HEARTBEAT = 20.0  # seconds of silence before a keep-alive comment
MAX_SECONDS = 3600.0  # end old streams; the browser reconnects with a fresh snapshot
MAX_STREAMS = 100  # protect the server from too many open connections

FINAL_STATUSES = {"FINISHED", "CANCELLED", "AWARDED"}

_active = 0


def active_streams() -> int:
    return _active


def sse(event: str, payload: dict) -> str:
    """One SSE message: an event name and a JSON body, ended by a blank line."""
    return f"event: {event}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"


def _change(old: dict | None, new: dict) -> dict | None:
    if old is None:
        return None
    if (old.get("home_score"), old.get("away_score")) != (new.get("home_score"), new.get("away_score")):
        kind = "goal"
    elif old.get("status") != new.get("status"):
        kind = "status"
    else:
        return None
    return {
        "id": new["id"],
        "kind": kind,
        "home": new.get("home"),
        "away": new.get("away"),
        "home_score": new.get("home_score"),
        "away_score": new.get("away_score"),
        "status": new.get("status"),
    }


def list_changes(old: list[dict], new: list[dict]) -> list[dict]:
    """Score and status changes between two match lists."""
    before = {m["id"]: m for m in old}
    out = []
    for m in new:
        c = _change(before.get(m["id"]), m)
        if c:
            out.append(c)
    return out


def match_changes(old: dict, new: dict) -> list[dict]:
    c = _change(old, new)
    return [c] if c else []


def is_final(match: dict | None) -> bool:
    return bool(match) and match.get("status") in FINAL_STATUSES


async def event_stream(
    first,
    fetch: Callable[[], Awaitable],
    is_disconnected: Callable[[], Awaitable[bool]],
    diff: Callable[[object, object], list[dict]],
    stop_when: Callable[[object], bool] | None = None,
):
    """Yield SSE text. `first` is the data already fetched by the endpoint."""
    global _active
    _active += 1
    try:
        started = last_write = time.monotonic()
        current = first
        yield "retry: 5000\n\n"
        yield sse("snapshot", {"data": current})
        if stop_when and stop_when(current):
            yield sse("done", {})  # nothing more will change: tell the browser to stop
            return
        while time.monotonic() - started < MAX_SECONDS:
            await asyncio.sleep(INTERVAL)
            if await is_disconnected():
                return
            try:
                new = await fetch()
            except Exception:
                new = None  # provider hiccup or rate limit: keep the stream, keep the old data
            if new is not None and new != current:
                yield sse("update", {"data": new, "changes": diff(current, new)})
                current = new
                last_write = time.monotonic()
                if stop_when and stop_when(current):
                    yield sse("done", {})
                    return
            elif time.monotonic() - last_write >= HEARTBEAT:
                yield ": ping\n\n"
                last_write = time.monotonic()
    finally:
        _active -= 1