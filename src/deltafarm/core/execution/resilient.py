from __future__ import annotations

import secrets
import time
from typing import Callable, TypeVar

T = TypeVar("T")

# builtins.ConnectionError covers requests.exceptions.ConnectionError (it
# subclasses OSError/ConnectionError), but requests.exceptions.Timeout derives
# from IOError, NOT builtins.TimeoutError — so include the requests types
# explicitly or a live read/connect timeout would escape the retry loop.
_TRANSIENT = [ConnectionError, TimeoutError]
try:  # pragma: no cover - depends on requests being installed (it is, via the SDK)
    import requests.exceptions as _rexc
    _TRANSIENT += [_rexc.ConnectionError, _rexc.Timeout]
except Exception:  # pragma: no cover
    pass
TRANSIENT = tuple(_TRANSIENT)

try:  # real SDK type when available; tests don't need it
    from hyperliquid.utils.types import Cloid
except Exception:  # pragma: no cover
    Cloid = None


def new_cloid():
    """A fresh 128-bit client order id. Reuse the SAME cloid across retries of
    one logical order so a resend is idempotent (the exchange dedupes)."""
    h = "0x" + secrets.token_hex(16)
    return Cloid.from_str(h) if Cloid is not None else h


def submit_with_retry(fn: Callable[[], T], retries: int = 2,
                      base_delay: float = 0.5,
                      sleep: Callable[[float], None] = time.sleep) -> T:
    """Call `fn` up to `retries`+1 times, backing off on TRANSIENT errors only.
    Non-transient exceptions (logic/validation) propagate immediately."""
    last: BaseException | None = None
    for attempt in range(retries + 1):
        try:
            return fn()
        except TRANSIENT as e:
            last = e
            if attempt < retries:
                sleep(base_delay * (2 ** attempt))
    assert last is not None
    raise last
