"""TickerResolver: resolves standard tickers to Trading 212 format.

Fetches the full instrument list from Trading 212's /equity/metadata/instruments
endpoint at startup, caches in memory, and refreshes at most once per 24 hours.
"""

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional, Protocol

import requests

logger = logging.getLogger(__name__)

# Default cache TTL: 24 hours
CACHE_TTL = timedelta(hours=24)

# Trading 212 instrument list endpoint path
INSTRUMENTS_ENDPOINT = "/equity/metadata/instruments"


class Clock(Protocol):
    """Protocol for injectable clock (supports testing)."""

    def now(self) -> datetime: ...


class SystemClock:
    """Default clock using real system time."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class InstrumentNotAvailableError(Exception):
    """Raised when a ticker cannot be resolved to a Trading 212 instrument."""

    def __init__(self, ticker: str):
        self.ticker = ticker
        super().__init__(
            f"Instrument not available on Trading 212: '{ticker}'"
        )


class TickerResolver:
    """Resolves standard ticker symbols to Trading 212 format.

    Uses a cached instrument list from the Trading 212 API.
    The cache is refreshed at most once per 24 hours.
    If a refresh fails, stale cache is used with a warning logged.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://demo.trading212.com/api/v0",
        clock: Optional[Clock] = None,
        http_session: Optional[requests.Session] = None,
    ):
        """Initialize the TickerResolver.

        Args:
            api_key: Trading 212 API key for authentication.
            base_url: Trading 212 API base URL.
            clock: Injectable clock for testing. Defaults to SystemClock.
            http_session: Optional requests.Session for HTTP calls.
        """
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._clock = clock or SystemClock()
        self._session = http_session or requests.Session()

        # Cache: mapping from standard ticker -> Trading 212 ticker
        self._cache: dict[str, str] = {}
        # Reverse lookup helpers
        self._t212_to_standard: dict[str, str] = {}
        # Raw instruments for additional matching
        self._instruments: list[dict] = []
        # Last successful refresh time
        self._last_refreshed: Optional[datetime] = None

    def initialize(self) -> None:
        """Fetch and cache the instrument list at startup.

        Should be called once when the service starts.
        Raises on failure since there's no stale cache to fall back on.
        """
        self._refresh_cache()

    def resolve(self, standard_ticker: str) -> str:
        """Resolve a standard ticker to Trading 212 format.

        Args:
            standard_ticker: Standard ticker (e.g. "AAPL", "VWRL.L").

        Returns:
            Trading 212 ticker format (e.g. "AAPL_US_EQ", "VWRL_EQ").

        Raises:
            InstrumentNotAvailableError: If ticker not found in cache.
        """
        self._refresh_if_stale()

        # Normalize input
        ticker = standard_ticker.strip().upper()

        # Direct lookup
        if ticker in self._cache:
            return self._cache[ticker]

        # Try without exchange suffix (e.g. "VWRL.L" -> "VWRL")
        base_ticker = ticker.split(".")[0] if "." in ticker else ticker
        if base_ticker in self._cache and base_ticker != ticker:
            return self._cache[base_ticker]

        raise InstrumentNotAvailableError(standard_ticker)

    @property
    def cache_age(self) -> Optional[timedelta]:
        """Return how old the cache is, or None if never refreshed."""
        if self._last_refreshed is None:
            return None
        return self._clock.now() - self._last_refreshed

    @property
    def is_cache_stale(self) -> bool:
        """Check if the cache is older than 24 hours."""
        if self._last_refreshed is None:
            return True
        return (self._clock.now() - self._last_refreshed) > CACHE_TTL

    def _refresh_if_stale(self) -> None:
        """Refresh cache if it's older than 24 hours."""
        if not self.is_cache_stale:
            return

        try:
            self._refresh_cache()
        except Exception as e:
            if self._cache:
                logger.warning(
                    "Failed to refresh instrument cache, using stale cache: %s", e
                )
            else:
                raise

    def _refresh_cache(self) -> None:
        """Fetch the instrument list from Trading 212 and rebuild cache."""
        url = f"{self._base_url}{INSTRUMENTS_ENDPOINT}"
        headers = {"Authorization": self._api_key}

        response = self._session.get(url, headers=headers, timeout=30)
        response.raise_for_status()

        instruments = response.json()
        self._build_cache(instruments)
        self._last_refreshed = self._clock.now()

        logger.info(
            "Instrument cache refreshed: %d instruments loaded",
            len(instruments),
        )

    def _build_cache(self, instruments: list[dict]) -> None:
        """Build lookup cache from the instrument list.

        Trading 212 instruments have a `ticker` field in their format
        (e.g. "AAPL_US_EQ"). We derive standard tickers by stripping
        known suffixes like "_US_EQ", "_EQ", etc.

        We also index by `shortName` and `isin` if available.
        """
        cache: dict[str, str] = {}
        t212_to_standard: dict[str, str] = {}

        for instrument in instruments:
            t212_ticker = instrument.get("ticker", "")
            if not t212_ticker:
                continue

            # Derive standard ticker by stripping Trading 212 suffixes
            standard_tickers = self._derive_standard_tickers(
                t212_ticker, instrument
            )

            for std_ticker in standard_tickers:
                std_upper = std_ticker.upper()
                # Don't overwrite if already mapped (first match wins)
                if std_upper not in cache:
                    cache[std_upper] = t212_ticker
                    t212_to_standard[t212_ticker] = std_upper

        self._cache = cache
        self._t212_to_standard = t212_to_standard
        self._instruments = instruments

    def _derive_standard_tickers(
        self, t212_ticker: str, instrument: dict
    ) -> list[str]:
        """Derive standard ticker symbols from a Trading 212 instrument.

        Strategies:
        1. Strip known suffixes (_US_EQ, _EQ, _UK_EQ, etc.) from t212 ticker
        2. Use shortName if available
        3. Add LSE suffix (.L) variant for UK instruments

        Args:
            t212_ticker: The Trading 212 format ticker.
            instrument: Full instrument data dict.

        Returns:
            List of possible standard ticker representations.
        """
        results = []

        # Strategy 1: Strip Trading 212 suffixes to get base symbol
        # Common patterns: AAPL_US_EQ, VWRL_EQ, HSBA_UK_EQ, VOD_L_EQ
        base = self._strip_t212_suffix(t212_ticker)
        if base:
            results.append(base)

            # For UK instruments, also register with .L suffix
            # Detect UK by suffix pattern or exchange field
            exchange = instrument.get("exchange", "")
            currency = instrument.get("currencyCode", "")
            if (
                "_UK_" in t212_ticker
                or "_L_" in t212_ticker
                or exchange in ("LSE", "LONDON")
                or currency == "GBP"
            ):
                results.append(f"{base}.L")

        # Strategy 2: Use shortName field if present
        short_name = instrument.get("shortName", "")
        if short_name and short_name.upper() not in [r.upper() for r in results]:
            results.append(short_name)

        return results

    @staticmethod
    def _strip_t212_suffix(t212_ticker: str) -> str:
        """Strip Trading 212 suffix to extract the base ticker symbol.

        Known patterns:
        - AAPL_US_EQ -> AAPL
        - VWRL_EQ -> VWRL
        - HSBA_UK_EQ -> HSBA
        - VOD_L_EQ -> VOD
        - MSFT_US_EQ -> MSFT

        General approach: remove trailing _*_EQ or _EQ patterns.
        """
        # Remove trailing _EQ first, then known market suffixes
        # Pattern: {BASE}_{MARKET}_{TYPE} or {BASE}_{TYPE}
        pattern = r"^(.+?)(?:_(?:US|UK|L|DE|FR|NL|ES|IT))?_EQ$"
        match = re.match(pattern, t212_ticker, re.IGNORECASE)
        if match:
            return match.group(1)

        # Fallback: just strip trailing _EQ
        if t212_ticker.upper().endswith("_EQ"):
            return t212_ticker[:-3]

        # No suffix found, return as-is
        return t212_ticker
