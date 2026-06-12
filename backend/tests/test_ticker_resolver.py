"""Unit tests for TickerResolver with mocked HTTP responses.

Tests cover:
- Successful resolution of standard tickers
- Cache refresh after 24h TTL
- Stale cache fallback when refresh fails
- Ticker not found (InstrumentNotAvailableError)
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.services.ticker_resolver import (
    CACHE_TTL,
    InstrumentNotAvailableError,
    TickerResolver,
)


# --- Test fixtures ---


class FakeClock:
    """Controllable clock for testing."""

    def __init__(self, initial: datetime | None = None):
        self._now = initial or datetime(2024, 1, 15, 10, 0, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta


SAMPLE_INSTRUMENTS = [
    {"ticker": "AAPL_US_EQ", "shortName": "AAPL", "exchange": "NASDAQ", "currencyCode": "USD"},
    {"ticker": "MSFT_US_EQ", "shortName": "MSFT", "exchange": "NASDAQ", "currencyCode": "USD"},
    {"ticker": "VWRL_EQ", "shortName": "VWRL", "exchange": "LSE", "currencyCode": "GBP"},
    {"ticker": "HSBA_UK_EQ", "shortName": "HSBA", "exchange": "LSE", "currencyCode": "GBP"},
    {"ticker": "VOD_L_EQ", "shortName": "VOD", "exchange": "LSE", "currencyCode": "GBP"},
    {"ticker": "TSLA_US_EQ", "shortName": "TSLA", "exchange": "NASDAQ", "currencyCode": "USD"},
]


def _make_mock_session(instruments: list[dict] | None = None, status_code: int = 200):
    """Create a mock session that returns the given instruments."""
    session = MagicMock(spec=requests.Session)
    response = MagicMock()
    response.status_code = status_code
    if status_code == 200:
        response.json.return_value = instruments or SAMPLE_INSTRUMENTS
        response.raise_for_status = MagicMock()
    else:
        response.raise_for_status.side_effect = requests.HTTPError(
            f"{status_code} Error"
        )
    session.get.return_value = response
    return session


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def resolver(clock):
    """Create a TickerResolver with mocked HTTP and fake clock."""
    session = _make_mock_session()
    resolver = TickerResolver(
        api_key="test-api-key",
        base_url="https://demo.trading212.com/api/v0",
        clock=clock,
        http_session=session,
    )
    resolver.initialize()
    return resolver


# --- Tests: Successful resolution ---


class TestSuccessfulResolution:
    """Tests for resolving standard tickers to Trading 212 format."""

    def test_resolve_us_ticker(self, resolver):
        """Resolve a standard US ticker like AAPL."""
        assert resolver.resolve("AAPL") == "AAPL_US_EQ"

    def test_resolve_us_ticker_lowercase(self, resolver):
        """Resolve works case-insensitively."""
        assert resolver.resolve("aapl") == "AAPL_US_EQ"

    def test_resolve_us_ticker_with_whitespace(self, resolver):
        """Resolve strips whitespace."""
        assert resolver.resolve("  MSFT  ") == "MSFT_US_EQ"

    def test_resolve_uk_ticker_with_dot_l_suffix(self, resolver):
        """Resolve UK tickers with .L suffix."""
        assert resolver.resolve("VWRL.L") == "VWRL_EQ"

    def test_resolve_uk_ticker_without_suffix(self, resolver):
        """Resolve UK tickers without .L suffix via base name."""
        assert resolver.resolve("VWRL") == "VWRL_EQ"

    def test_resolve_uk_ticker_hsba(self, resolver):
        """Resolve HSBA (UK large-cap)."""
        assert resolver.resolve("HSBA") == "HSBA_UK_EQ"

    def test_resolve_uk_ticker_hsba_with_l_suffix(self, resolver):
        """Resolve HSBA.L variant."""
        assert resolver.resolve("HSBA.L") == "HSBA_UK_EQ"

    def test_resolve_vod(self, resolver):
        """Resolve VOD (Vodafone, LSE format _L_EQ)."""
        assert resolver.resolve("VOD") == "VOD_L_EQ"

    def test_resolve_vod_with_l_suffix(self, resolver):
        """Resolve VOD.L variant."""
        assert resolver.resolve("VOD.L") == "VOD_L_EQ"


# --- Tests: Cache refresh ---


class TestCacheRefresh:
    """Tests for cache TTL and refresh behavior."""

    def test_cache_not_stale_within_24h(self, resolver, clock):
        """Cache should not be stale within 24 hours."""
        clock.advance(timedelta(hours=23, minutes=59))
        assert not resolver.is_cache_stale

    def test_cache_stale_after_24h(self, resolver, clock):
        """Cache should be stale after 24 hours."""
        clock.advance(timedelta(hours=24, seconds=1))
        assert resolver.is_cache_stale

    def test_resolve_triggers_refresh_when_stale(self, clock):
        """Resolving a ticker should trigger a refresh when cache is stale."""
        session = _make_mock_session()
        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # One call for initialize
        assert session.get.call_count == 1

        # Advance past TTL
        clock.advance(timedelta(hours=25))

        # Resolve should trigger a refresh
        result = resolver.resolve("AAPL")
        assert result == "AAPL_US_EQ"
        assert session.get.call_count == 2

    def test_no_refresh_within_ttl(self, clock):
        """No extra HTTP call when cache is fresh."""
        session = _make_mock_session()
        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # Advance within TTL
        clock.advance(timedelta(hours=12))
        resolver.resolve("AAPL")

        # Should still be only 1 HTTP call (initialize)
        assert session.get.call_count == 1

    def test_refresh_updates_cache_with_new_instruments(self, clock):
        """After refresh, newly added instruments should be resolvable."""
        initial_instruments = [
            {"ticker": "AAPL_US_EQ", "shortName": "AAPL", "exchange": "NASDAQ", "currencyCode": "USD"},
        ]
        updated_instruments = [
            {"ticker": "AAPL_US_EQ", "shortName": "AAPL", "exchange": "NASDAQ", "currencyCode": "USD"},
            {"ticker": "GOOG_US_EQ", "shortName": "GOOG", "exchange": "NASDAQ", "currencyCode": "USD"},
        ]

        session = MagicMock(spec=requests.Session)
        # First call returns initial, second returns updated
        resp1 = MagicMock()
        resp1.status_code = 200
        resp1.json.return_value = initial_instruments
        resp1.raise_for_status = MagicMock()

        resp2 = MagicMock()
        resp2.status_code = 200
        resp2.json.return_value = updated_instruments
        resp2.raise_for_status = MagicMock()

        session.get.side_effect = [resp1, resp2]

        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # GOOG not available yet
        with pytest.raises(InstrumentNotAvailableError):
            resolver.resolve("GOOG")

        # Advance past TTL
        clock.advance(timedelta(hours=25))

        # Now GOOG should resolve
        assert resolver.resolve("GOOG") == "GOOG_US_EQ"


# --- Tests: Stale cache fallback ---


class TestStaleCacheFallback:
    """Tests for using stale cache when refresh fails."""

    def test_stale_cache_used_on_refresh_failure(self, clock):
        """When refresh fails, stale cache is used and warning logged."""
        session = MagicMock(spec=requests.Session)

        # First call (initialize) succeeds
        resp_ok = MagicMock()
        resp_ok.status_code = 200
        resp_ok.json.return_value = SAMPLE_INSTRUMENTS
        resp_ok.raise_for_status = MagicMock()

        # Second call (refresh) fails
        resp_fail = MagicMock()
        resp_fail.status_code = 500
        resp_fail.raise_for_status.side_effect = requests.HTTPError("500 Server Error")

        session.get.side_effect = [resp_ok, resp_fail]

        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # Advance past TTL
        clock.advance(timedelta(hours=25))

        # Should still resolve using stale cache
        with patch("src.services.ticker_resolver.logger") as mock_logger:
            result = resolver.resolve("AAPL")
            assert result == "AAPL_US_EQ"
            # Warning should have been logged
            mock_logger.warning.assert_called_once()

    def test_initialize_raises_if_no_cache_exists(self, clock):
        """If no cache exists and fetch fails, initialize should raise."""
        session = _make_mock_session(status_code=500)

        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )

        with pytest.raises(requests.HTTPError):
            resolver.initialize()


# --- Tests: Ticker not found ---


class TestTickerNotFound:
    """Tests for InstrumentNotAvailableError when ticker not in cache."""

    def test_unknown_ticker_raises_error(self, resolver):
        """Unknown ticker raises InstrumentNotAvailableError."""
        with pytest.raises(InstrumentNotAvailableError) as exc_info:
            resolver.resolve("UNKNOWN_TICKER")
        assert "UNKNOWN_TICKER" in str(exc_info.value)

    def test_error_includes_ticker_in_message(self, resolver):
        """Error message includes the ticker that failed."""
        with pytest.raises(InstrumentNotAvailableError) as exc_info:
            resolver.resolve("XYZ123")
        assert exc_info.value.ticker == "XYZ123"

    def test_empty_ticker_raises_error(self, resolver):
        """Empty string raises InstrumentNotAvailableError."""
        with pytest.raises(InstrumentNotAvailableError):
            resolver.resolve("")

    def test_partial_match_does_not_resolve(self, resolver):
        """Partial ticker matches should not resolve."""
        with pytest.raises(InstrumentNotAvailableError):
            resolver.resolve("AAP")  # Not "AAPL"


# --- Tests: API interaction ---


class TestAPIInteraction:
    """Tests for correct API call format."""

    def test_correct_endpoint_called(self, clock):
        """Verify the correct Trading 212 endpoint is called."""
        session = _make_mock_session()
        resolver = TickerResolver(
            api_key="my-api-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        session.get.assert_called_once_with(
            "https://demo.trading212.com/api/v0/equity/metadata/instruments",
            headers={"Authorization": "my-api-key"},
            timeout=30,
        )

    def test_live_environment_url(self, clock):
        """Live environment uses the correct base URL."""
        session = _make_mock_session()
        resolver = TickerResolver(
            api_key="live-key",
            base_url="https://live.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        session.get.assert_called_once_with(
            "https://live.trading212.com/api/v0/equity/metadata/instruments",
            headers={"Authorization": "live-key"},
            timeout=30,
        )


# --- Tests: Edge cases ---


class TestEdgeCases:
    """Tests for edge cases in ticker resolution."""

    def test_instrument_with_no_ticker_field_skipped(self, clock):
        """Instruments without a ticker field are skipped."""
        instruments = [
            {"shortName": "AAPL", "exchange": "NASDAQ"},  # no 'ticker'
            {"ticker": "MSFT_US_EQ", "shortName": "MSFT", "exchange": "NASDAQ", "currencyCode": "USD"},
        ]
        session = _make_mock_session(instruments)
        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        # MSFT should resolve fine
        assert resolver.resolve("MSFT") == "MSFT_US_EQ"
        # AAPL should not resolve (no ticker field)
        with pytest.raises(InstrumentNotAvailableError):
            resolver.resolve("AAPL")

    def test_empty_instrument_list(self, clock):
        """Empty instrument list results in no resolutions."""
        session = _make_mock_session([])
        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )
        resolver.initialize()

        with pytest.raises(InstrumentNotAvailableError):
            resolver.resolve("AAPL")

    def test_cache_age_property(self, clock):
        """cache_age returns correct timedelta."""
        session = _make_mock_session()
        resolver = TickerResolver(
            api_key="test-key",
            base_url="https://demo.trading212.com/api/v0",
            clock=clock,
            http_session=session,
        )

        # Before initialize, no age
        assert resolver.cache_age is None

        resolver.initialize()
        assert resolver.cache_age == timedelta(0)

        clock.advance(timedelta(hours=5))
        assert resolver.cache_age == timedelta(hours=5)
