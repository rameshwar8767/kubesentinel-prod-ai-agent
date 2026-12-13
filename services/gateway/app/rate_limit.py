"""Per-caller sliding-window rate limiter for the KubeSentinel API Gateway."""

from collections import defaultdict, deque
from threading import Lock
import time


class SlidingWindowRateLimiter:
    """Thread-safe in-memory rate limiter keyed by caller identifier."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow_request(self, key: str, now: float | None = None) -> tuple[bool, int]:
        """Check and record a request; returns (allowed, retry_after_seconds)."""
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds

        with self._lock:
            timestamps = self._hits[key]
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (current - timestamps[0])) + 1)
                return False, retry_after

            timestamps.append(current)
            return True, 0

    def reset(self) -> None:
        """Clear all recorded rate-limit state (used by tests)."""
        with self._lock:
            self._hits.clear()
