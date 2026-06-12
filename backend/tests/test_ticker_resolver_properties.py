"""Property-based tests for ticker resolution from cached instrument list.

# Feature: ai-stock-trading-agent, Property 14: Ticker resolution from cached instrument list

**Validates: Requirements 11.2, 11.4**

Property 14: Ticker resolution from cached instrument list
- For ANY standard ticker that exists in the cached Trading 212 instrument list,
  the TickerResolver SHALL resolve it to the corresponding Trading_212_Ticker.
- For ANY ticker NOT in the list, it SHALL return an error.
- The cache SHALL be refreshed at most once per 24-hour period.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
import requests
from hypothesis import given, assume, settings, HealthCheck
from hypothesis import strategies as st

from src.services.ticker_resolver import (
    CACHE_TTL,
    InstrumentNotAvailableError,
    TickerResolver,
)


# --- Hypothesis Strategies ---

# Strategy for generating valid Trading 212 ticker suffixes
t212_suffix_st = st.sampled_from(["_US_EQ", "_UK_EQ", "_EQ", "_L_EQ", "_DE_EQ", "_FR_EQ"])

# Strategy for generating base ticker symbols (1-5 uppercase letters)
base_ticker_st = st.text(
    alphabet=st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    min_size=1,
    max_size=5,
)

# Strategy for generating exchange names
exchange_st = st.sampled_from(["NASDAQ", "NYSE", "LSE", "LONDON", "XETRA", ""])

# Strategy for generating currency codes
currency_st = st.sampled_from(["USD", "GBP", "EUR"])

# Strategy for generating a list of instruments (1-20 instruments)
instrument_st = st.fixed_dictionaries({
    "base": base_ticker_st,
    "suffix": t212_suffix_st,
    "exchange": exchange_st,
    "currency": currency_st,
})

instrument_list_st = st.lists(instrument_st, min_size=1, max_size=20, unique_by=lambda x: x["base"])

# Strategy for hours elapsed since last refresh (for cache timing tests)
hours_within_ttl_st = st.floats(min_value=0.0, max_value=23.99, allow_nan=False, allow_infinity=False)
hours_beyond_ttl_st = st.floats(min_value=24.01, max_value=72.0, allow_nan=False, allow_infinity=False)

# Strategy for generating unknown tickers guaranteed not to be in a set
unknown_ticker_st = st.text(
    alphabet=st.sampled_from("0123456789"),
    min_size=6,
    max_size=10,
)


# --- Helpers ---


class FakeClock:
    """Controllable clock for testing."""

    def __init__(self, initial: datetime | None = None):
        self._now = initial or datetime(2024, 6, 15, 10, 0, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta


def _build_instruments_from_spec(instrument_specs: list[dict]) -> list[dict]:
    """Convert strategy-generated specs into Trading 212 instrument format."""
    instruments = []
    for spec in instrument_specs:
        t212_ticker = f"{spec['base']}{spec['suffix']}"
        instrument = {
            "ticker": t212_ticker,
            "shortName": spec["base"],
            "exchange": spec["exchange"],
            "currencyCode": spec["currency"],
        }
        instruments.append(instrument)
    return instruments


def _make_mock_session(instruments: list[dict]) -> MagicMock:
    """Create a mock HTTP session returning given instruments."""
    session = MagicMock(spec=requests.Session)
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = instruments
    response.raise_for_status = MagicMock()
    session.get.return_value = response
    return session


def _make_counting_session(instruments: list[dict]):
    """Create a mock session that counts how many times get() is called."""
    session = MagicMock(spec=requests.Session)
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = instruments
    response.raise_for_status = MagicMock()
    session.get.return_value = response
    return session


# --- Property Tests ---


class TestTickerResolutionProperties:
    """Property 14: Ticker resolution from cached instrument list.

    **Validates: Requirements 11.2, 11.4**
    """

    @given(instrument_specs=instrument_list_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_valid_tickers_resolve_to_correct_t212_format(self, instrument_specs: list[dict]):
        """For ANY standard ticker that exists in the cached instrument list,
        the TickerResolver SHALL resolve it to the corresponding Trading_212_Ticker.

        **Validates: Requirements 11.2**
        """
        instruments = _build_instruments_from_spec(instrument_specs)
        session = _make_mock_session(instruments)
        clock = FakeClock()

        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # For each instrument in the cache, resolving by shortName should succeed
        for spec in instrument_specs:
            t212_ticker = f"{spec['base']}{spec['suffix']}"
            result = resolver.resolve(spec["base"])
            assert result == t212_ticker, (
                f"Expected resolve('{spec['base']}') == '{t212_ticker}', got '{result}'"
            )

    @given(instrument_specs=instrument_list_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_valid_tickers_resolve_case_insensitively(self, instrument_specs: list[dict]):
        """For ANY standard ticker in the cache, resolution SHALL work regardless
        of input case (uppercase, lowercase, mixed).

        **Validates: Requirements 11.2**
        """
        instruments = _build_instruments_from_spec(instrument_specs)
        session = _make_mock_session(instruments)
        clock = FakeClock()

        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        for spec in instrument_specs:
            t212_ticker = f"{spec['base']}{spec['suffix']}"
            # Try lowercase
            result_lower = resolver.resolve(spec["base"].lower())
            assert result_lower == t212_ticker
            # Try mixed case (first char lower, rest upper)
            mixed = spec["base"][0].lower() + spec["base"][1:].upper() if len(spec["base"]) > 1 else spec["base"].lower()
            result_mixed = resolver.resolve(mixed)
            assert result_mixed == t212_ticker

    @given(
        instrument_specs=instrument_list_st,
        unknown_ticker=unknown_ticker_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_unknown_tickers_return_error(self, instrument_specs: list[dict], unknown_ticker: str):
        """For ANY ticker NOT in the cached instrument list,
        the TickerResolver SHALL return an error (InstrumentNotAvailableError).

        **Validates: Requirements 11.2**
        """
        instruments = _build_instruments_from_spec(instrument_specs)
        session = _make_mock_session(instruments)
        clock = FakeClock()

        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # Ensure unknown_ticker is truly not in any of the mapped tickers
        known_tickers = {spec["base"].upper() for spec in instrument_specs}
        assume(unknown_ticker.upper() not in known_tickers)

        with pytest.raises(InstrumentNotAvailableError) as exc_info:
            resolver.resolve(unknown_ticker)
        assert exc_info.value.ticker == unknown_ticker

    @given(
        instrument_specs=instrument_list_st,
        hours_elapsed=hours_within_ttl_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_cache_not_refreshed_within_24_hours(self, instrument_specs: list[dict], hours_elapsed: float):
        """The cache SHALL NOT be refreshed if less than 24 hours have elapsed
        since the last refresh (at most once per 24-hour period).

        **Validates: Requirements 11.4**
        """
        instruments = _build_instruments_from_spec(instrument_specs)
        session = _make_counting_session(instruments)
        clock = FakeClock()

        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # 1 call for initialize
        assert session.get.call_count == 1

        # Advance time within the 24h window
        clock.advance(timedelta(hours=hours_elapsed))

        # Resolve a ticker - should NOT trigger another refresh
        try:
            resolver.resolve(instrument_specs[0]["base"])
        except InstrumentNotAvailableError:
            pass

        # Still only 1 HTTP call (from initialize)
        assert session.get.call_count == 1, (
            f"Expected 1 HTTP call, got {session.get.call_count} "
            f"after {hours_elapsed:.2f} hours (within 24h TTL)"
        )

    @given(
        instrument_specs=instrument_list_st,
        hours_elapsed=hours_beyond_ttl_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_cache_refreshed_after_24_hours(self, instrument_specs: list[dict], hours_elapsed: float):
        """The cache SHALL be refreshed when more than 24 hours have elapsed,
        but at most once per resolve call (not repeatedly).

        **Validates: Requirements 11.4**
        """
        instruments = _build_instruments_from_spec(instrument_specs)
        session = _make_counting_session(instruments)
        clock = FakeClock()

        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # 1 call for initialize
        assert session.get.call_count == 1

        # Advance past the 24h TTL
        clock.advance(timedelta(hours=hours_elapsed))

        # Resolve a ticker - should trigger exactly one refresh
        try:
            resolver.resolve(instrument_specs[0]["base"])
        except InstrumentNotAvailableError:
            pass

        # Exactly 2 HTTP calls: 1 for initialize + 1 for refresh
        assert session.get.call_count == 2, (
            f"Expected 2 HTTP calls (init + refresh), got {session.get.call_count} "
            f"after {hours_elapsed:.2f} hours (beyond 24h TTL)"
        )

    @given(
        instrument_specs=instrument_list_st,
        hours_elapsed=hours_beyond_ttl_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_no_double_refresh_within_same_period(self, instrument_specs: list[dict], hours_elapsed: float):
        """After a refresh, subsequent resolves within the next 24 hours
        SHALL NOT trigger another refresh (at most once per 24h period).

        **Validates: Requirements 11.4**
        """
        instruments = _build_instruments_from_spec(instrument_specs)
        session = _make_counting_session(instruments)
        clock = FakeClock()

        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # Advance past TTL and trigger a refresh
        clock.advance(timedelta(hours=hours_elapsed))
        try:
            resolver.resolve(instrument_specs[0]["base"])
        except InstrumentNotAvailableError:
            pass

        # Now we should have 2 calls (init + 1 refresh)
        assert session.get.call_count == 2

        # Multiple resolves after refresh (without advancing time further) should NOT refresh again
        for spec in instrument_specs:
            try:
                resolver.resolve(spec["base"])
            except InstrumentNotAvailableError:
                pass

        # Still only 2 calls - no extra refreshes
        assert session.get.call_count == 2, (
            f"Expected 2 HTTP calls after multiple resolves post-refresh, "
            f"got {session.get.call_count}"
        )
