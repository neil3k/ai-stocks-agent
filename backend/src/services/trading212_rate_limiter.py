"""Trading 212 Rate Limiter (Token-Bucket per Endpoint).

Enforces Trading 212 per-endpoint rate limits using a token-bucket algorithm.
Queues excess requests for delayed execution (never drops). Handles HTTP 429
responses with Retry-After header (or 60s default).

Endpoint categories and limits:
  - market_order: 50 requests/minute (~0.833 tokens/sec)
  - limit_order: 1 request/2 seconds
  - pending_orders: 1 request/5 seconds
  - single_order: 1 request/1 second

Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6
"""

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

logger = logging.getLogger(__name__)


class EndpointCategory(str, Enum):
    """Trading 212 endpoint categories with distinct rate limits."""

    MARKET_ORDER = "market_order"
    LIMIT_ORDER = "limit_order"
    PENDING_ORDERS = "pending_orders"
    SINGLE_ORDER = "single_order"


@dataclass(frozen=True)
class BucketConfig:
    """Configuration for a token bucket.

    Attributes:
        max_tokens: Maximum capacity of the bucket.
        refill_rate: Tokens added per second.
    """

    max_tokens: float
    refill_rate: float


# Default bucket configurations per endpoint category.
# market_order: 50 req/min = max 50 tokens, refill at 50/60 ≈ 0.8333 tokens/sec
# limit_order: 1 req/2s = max 1 token, refill at 0.5 tokens/sec
# pending_orders: 1 req/5s = max 1 token, refill at 0.2 tokens/sec
# single_order: 1 req/1s = max 1 token, refill at 1.0 tokens/sec
DEFAULT_BUCKET_CONFIGS: dict[EndpointCategory, BucketConfig] = {
    EndpointCategory.MARKET_ORDER: BucketConfig(max_tokens=50, refill_rate=50.0 / 60.0),
    EndpointCategory.LIMIT_ORDER: BucketConfig(max_tokens=1, refill_rate=0.5),
    EndpointCategory.PENDING_ORDERS: BucketConfig(max_tokens=1, refill_rate=0.2),
    EndpointCategory.SINGLE_ORDER: BucketConfig(max_tokens=1, refill_rate=1.0),
}

# Default wait time when HTTP 429 has no Retry-After header
DEFAULT_RETRY_AFTER_SECONDS: float = 60.0


class TokenBucket:
    """A single token bucket for rate limiting.

    Tokens are consumed on each request. Tokens refill at a constant rate
    up to max_tokens capacity. Thread-safe via a lock.

    Attributes:
        _max_tokens: Maximum bucket capacity.
        _refill_rate: Tokens added per second.
        _tokens: Current token count (float for fractional accumulation).
        _last_refill_time: Timestamp of last token refill.
        _clock: Callable returning current time as float (seconds since epoch).
        _lock: Thread lock for safe concurrent access.
    """

    def __init__(
        self,
        config: BucketConfig,
        clock: Optional[Callable[[], float]] = None,
    ):
        """Initialise a token bucket.

        Args:
            config: Bucket configuration (max_tokens, refill_rate).
            clock: Optional callable returning current time in seconds
                   (monotonic). Defaults to time.monotonic.
        """
        self._max_tokens = config.max_tokens
        self._refill_rate = config.refill_rate
        self._clock = clock or time.monotonic
        self._tokens: float = config.max_tokens
        self._last_refill_time: float = self._clock()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        """Refill tokens based on elapsed time since last refill."""
        now = self._clock()
        elapsed = now - self._last_refill_time
        if elapsed > 0:
            new_tokens = elapsed * self._refill_rate
            self._tokens = min(self._max_tokens, self._tokens + new_tokens)
            self._last_refill_time = now

    def try_consume(self) -> bool:
        """Try to consume a token without blocking.

        Returns:
            True if a token was consumed, False if none available.
        """
        with self._lock:
            self._refill()
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return True
            return False

    def time_until_available(self) -> float:
        """Calculate time in seconds until at least 1 token is available.

        Returns:
            Seconds to wait, or 0.0 if a token is available now.
        """
        with self._lock:
            self._refill()
            if self._tokens >= 1.0:
                return 0.0
            deficit = 1.0 - self._tokens
            return deficit / self._refill_rate

    @property
    def tokens(self) -> float:
        """Current available tokens (refilled before reading)."""
        with self._lock:
            self._refill()
            return self._tokens

    @property
    def max_tokens(self) -> float:
        """Maximum bucket capacity."""
        return self._max_tokens

    @property
    def refill_rate(self) -> float:
        """Token refill rate (tokens per second)."""
        return self._refill_rate

    def drain(self) -> None:
        """Set tokens to zero (used when handling 429 responses)."""
        with self._lock:
            self._tokens = 0.0
            self._last_refill_time = self._clock()


class Trading212RateLimiter:
    """Rate limiter for Trading 212 API using token-bucket per endpoint.

    Enforces per-endpoint rate limits, queues excess requests for delayed
    execution, and handles HTTP 429 responses with Retry-After.

    Interface:
        - acquire(category): Block until a token is available for the category.
        - try_acquire(category): Non-blocking attempt to acquire a token.
        - wait_time(category): Time until a token is available.
        - handle_429(category, retry_after): Handle a 429 response.
        - get_bucket(category): Get the bucket for a category.

    Attributes:
        _buckets: Dict mapping EndpointCategory to TokenBucket.
        _retry_until: Dict mapping EndpointCategory to a timestamp until which
                      requests should wait (set by handle_429).
        _sleep_fn: Callable for sleeping (injectable for testing).
        _clock: Callable returning current time (injectable for testing).
    """

    def __init__(
        self,
        bucket_configs: Optional[dict[EndpointCategory, BucketConfig]] = None,
        clock: Optional[Callable[[], float]] = None,
        sleep_fn: Optional[Callable[[float], None]] = None,
    ):
        """Initialise the rate limiter.

        Args:
            bucket_configs: Optional custom bucket configs per endpoint.
                Defaults to DEFAULT_BUCKET_CONFIGS.
            clock: Optional callable returning current monotonic time in seconds.
                Defaults to time.monotonic.
            sleep_fn: Optional callable for sleeping. Defaults to time.sleep.
                Inject a custom sleep for testing.
        """
        configs = bucket_configs or DEFAULT_BUCKET_CONFIGS
        self._clock = clock or time.monotonic
        self._sleep_fn = sleep_fn or time.sleep

        self._buckets: dict[EndpointCategory, TokenBucket] = {
            category: TokenBucket(config=config, clock=self._clock)
            for category, config in configs.items()
        }

        # Tracks 429-imposed wait times per category
        self._retry_until: dict[EndpointCategory, float] = {
            category: 0.0 for category in configs
        }
        self._lock = threading.Lock()

    def acquire(self, category: EndpointCategory) -> None:
        """Block until a token is available for the given category.

        Queues the request by sleeping until a token becomes available.
        Also respects any 429 Retry-After wait period.

        Args:
            category: The endpoint category to acquire a token for.
        """
        while True:
            wait = self._get_wait_time(category)
            if wait <= 0:
                bucket = self._buckets[category]
                if bucket.try_consume():
                    logger.debug(f"Token acquired for {category.value}")
                    return
                # Minimal wait and retry
                wait = bucket.time_until_available()

            if wait > 0:
                logger.debug(
                    f"Rate limit: waiting {wait:.3f}s for {category.value}"
                )
                self._sleep_fn(wait)

    def try_acquire(self, category: EndpointCategory) -> bool:
        """Try to acquire a token without blocking.

        Returns:
            True if acquired, False if rate limit would be exceeded.
        """
        wait = self._get_wait_time(category)
        if wait > 0:
            return False
        return self._buckets[category].try_consume()

    def wait_time(self, category: EndpointCategory) -> float:
        """Get time in seconds until a token is available.

        Considers both the token bucket refill and any 429 wait period.

        Args:
            category: The endpoint category to check.

        Returns:
            Seconds to wait, or 0.0 if a token is available now.
        """
        return self._get_wait_time(category)

    def handle_429(
        self,
        category: EndpointCategory,
        retry_after: Optional[float] = None,
    ) -> float:
        """Handle an HTTP 429 Too Many Requests response.

        Drains the token bucket and sets a retry-after wait period.

        Args:
            category: The endpoint category that received 429.
            retry_after: Seconds to wait from Retry-After header.
                If None, uses DEFAULT_RETRY_AFTER_SECONDS (60s).

        Returns:
            The actual wait time that was set (in seconds).
        """
        wait_seconds = retry_after if retry_after is not None else DEFAULT_RETRY_AFTER_SECONDS

        with self._lock:
            self._retry_until[category] = self._clock() + wait_seconds

        # Drain the bucket so new tokens must refill from the retry time
        self._buckets[category].drain()

        logger.warning(
            f"HTTP 429 for {category.value}: waiting {wait_seconds:.1f}s "
            f"(Retry-After: {'header' if retry_after is not None else 'default 60s'})"
        )
        return wait_seconds

    def get_bucket(self, category: EndpointCategory) -> TokenBucket:
        """Get the token bucket for a category.

        Args:
            category: The endpoint category.

        Returns:
            The TokenBucket instance for this category.
        """
        return self._buckets[category]

    def _get_wait_time(self, category: EndpointCategory) -> float:
        """Calculate total wait time considering bucket and 429 wait.

        Returns the maximum of:
        - Time until token bucket has a token
        - Remaining 429 retry-after period
        """
        bucket_wait = self._buckets[category].time_until_available()

        with self._lock:
            retry_remaining = self._retry_until[category] - self._clock()

        retry_wait = max(0.0, retry_remaining)
        return max(bucket_wait, retry_wait)
