"""Bounded holds for background fax pages, scoped to the physical source."""
import math
import threading
import time

MAX_SECONDS = 1200
STALL_SECONDS = 45
_lock = threading.Lock()


def _pages(receiver, now):
    pages = getattr(receiver, "_fax_pages", None)
    if not pages:
        return {}
    for token, last_row in list(pages.items()):
        if now - last_row >= STALL_SECONDS:
            del pages[token]
    return pages


def begin(receiver):
    from owrx.config import Config
    config = Config.get()
    if "fax_priority" not in config or not config["fax_priority"]:
        return None
    with _lock:
        now = time.monotonic()
        pages = _pages(receiver, now)
        if not pages:
            receiver._fax_pages = pages
            receiver._fax_until = now + MAX_SECONDS
        # Overlapping pages share one deadline. After expiry allow the
        # scheduler a chance to run even when stations transmit back to back.
        if now >= receiver._fax_until:
            return None
        token = object()
        pages[token] = now
        return token


def progress(receiver, token):
    with _lock:
        now = time.monotonic()
        pages = _pages(receiver, now)
        if token in pages:
            pages[token] = now


def finish(receiver, token):
    with _lock:
        receiver._fax_pages.pop(token, None)


def status(receiver):
    with _lock:
        now = time.monotonic()
        pages = _pages(receiver, now)
        if not pages or now >= receiver._fax_until:
            return None
        state = dict(pages=len(pages), remaining=math.ceil(receiver._fax_until - now))
    from owrx.config import Config
    config = Config.get()
    if "fax_priority" in config and config["fax_priority"]:
        return state


def blocked(client, override, **request):
    """Called after normal access checks. Never echo a submitted magic key."""
    state = status(client.sdr)
    if not state:
        return False
    from owrx.gain_control import _signed_in
    signed_in = _signed_in(client)
    if override is True and signed_in:
        return False
    state.update(blocked=True, request=request if signed_in else None)
    client._fax_visible = True
    client.send({"type": "fax_priority", "value": state})
    return True
