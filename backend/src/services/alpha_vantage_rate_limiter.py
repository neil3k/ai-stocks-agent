"""Alpha Vantage Daily Rate Limiter.

Tracks requests per calendar day (UTC) and enforces a maximum of 25 requests
per day to remain within the Alpha Vantage free tier allocation. Supports
distributing requests across scheduled runs (approximately 8 per run).

Requirements: 1.3, 19.3
"""

import logging
from datetime import date, datetime, timezone
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# Maximum Alpha Vantage requests per calendar day (free tier)
MAX_DAILY_REQUESTS: int = 25

# Default number of scheduled runs per day (weekdays: 08:00, 12:00, 15:00 UTC)
_DEFAULT_RUNS_PER_DAY: int = 3


class AlphaVantageRateLimiter:
    """Rate limiter enforcing 25 requests per calendar day for Alpha Vantage.

    Tracks the number of requests made on the current calendar day (UTC).
    Resets the counter when a new calendar day begins. Optionally distributes
    a per-run budget across scheduled analysis runs.

    Interface:
        - can_make_request() -> bool: Check if a request is allowed.
        - record_request(): Record that a request was made.
        - get_per_run_budget() -> int: Get the recommended requests per run.
        - remaining_requests() -> int: Get remaining requests for today.

    Attributes:
        _request_count: Number of requests made on the current day.
        _current_date: The calendar date for the current count.
        _daily_limit: Maximum requests per day.
        _runs_per_day: Number of scheduled runs per day.
        _clock: Callable returning the current datetime (injectable for testing).
    """

    def __init__(
        self,
        daily_limit: int = MAX_DAILY_REQUESTS,
        runs_per_day: int = _DEFAULT_RUNS_PER_DAY,
        clock: Optional[Callable[[], datetime]] = None,
    ):
        """Initialise the rate limiter.

        Args:
            daily_limit: Maximum requests allowed per calendar day (default 25).
            runs_per_day: Number of scheduled runs per day for budget
                distribution (default 3).
            clock: Optional callable that returns the current datetime (UTC).
                   Defaults to datetime.now(timezone.utc) if not provided.
                   Inject a custom clock for testing day boundaries.
        """
        if daily_limit < 0:
            raise ValueError("daily_limit must be non-negative")
        if runs_per_day < 1:
            raise ValueError("runs_per_day must be at least 1")

        self._daily_limit = daily_limit
        self._runs_per_day = runs_per_day
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._current_date: date = self._get_today()
        self._request_count: int = 0

    def can_make_request(self) -> bool:
        """Check whether a request to Alpha Vantage is allowed.

        Returns True if fewer than the daily limit requests have been made
        on the current calendar day (UTC). Resets counter if the day has changed.

        Returns:
            True if a request is allowed, False if the daily limit is reached.
        """
        self._maybe_reset_counter()
        return self._request_count < self._daily_limit

    def record_request(self) -> None:
        """Record that a request to Alpha Vantage was made.

        Increments the daily counter by exactly 1. Resets the counter
        if the calendar day has changed before recording.
        """
        self._maybe_reset_counter()
        self._request_count += 1
        logger.debug(
            f"Alpha Vantage request recorded: "
            f"{self._request_count}/{self._daily_limit} "
            f"on {self._current_date}"
        )

    def get_per_run_budget(self) -> int:
        """Get the recommended number of requests for a single scheduled run.

        Distributes the daily limit evenly across the configured number
        of runs per day. This is advisory — requests are not hard-rejected
        based on per-run budget alone, only on the daily limit.

        Returns:
            Approximate number of requests to use per run.
        """
        return self._daily_limit // self._runs_per_day

    def remaining_requests(self) -> int:
        """Get the number of requests remaining for the current calendar day.

        Returns:
            Number of requests still available today (never negative).
        """
        self._maybe_reset_counter()
        return max(0, self._daily_limit - self._request_count)

    @property
    def daily_limit(self) -> int:
        """The configured daily request limit."""
        return self._daily_limit

    @property
    def request_count(self) -> int:
        """Current number of requests made today.

        Resets if the calendar day has changed.
        """
        self._maybe_reset_counter()
        return self._request_count

    @property
    def current_date(self) -> date:
        """The calendar date for the current counter."""
        self._maybe_reset_counter()
        return self._current_date

    def _maybe_reset_counter(self) -> None:
        """Reset the counter if the calendar day has changed."""
        today = self._get_today()
        if today != self._current_date:
            logger.info(
                f"New calendar day ({today}); resetting Alpha Vantage "
                f"request counter from {self._request_count}."
            )
            self._current_date = today
            self._request_count = 0

    def _get_today(self) -> date:
        """Get today's date from the clock."""
        return self._clock().date()
