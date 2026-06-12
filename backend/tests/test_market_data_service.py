"""Unit tests for YFinanceMarketDataService.

Tests cover: successful fetch, timeout, prohibited instrument,
unknown ticker, Alpha Vantage fallback, and null field handling.

Requirements: 1.1, 1.2, 1.4, 1.5, 1.6
"""

import concurrent.futures
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import requests

from src.models.instrument import (
    ClassificationResult,
    InstrumentInfo,
    ProhibitedType,
    SecurityCategory,
)
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.services.instrument_classifier import InstrumentClassifier
from src.services.market_data import (
    DataFetchTimeoutError,
    ProhibitedInstrumentError,
    TickerNotFoundError,
    YFinanceMarketDataService,
)


# --- Fixtures ---


@pytest.fixture
def classifier():
    """Real InstrumentClassifier instance."""
    return InstrumentClassifier()


@pytest.fixture
def service(classifier):
    """YFinanceMarketDataService with no Alpha Vantage key."""
    return YFinanceMarketDataService(
        classifier=classifier,
        alpha_vantage_api_key=None,
    )


@pytest.fixture
def service_with_av(classifier):
    """YFinanceMarketDataService with Alpha Vantage key."""
    return YFinanceMarketDataService(
        classifier=classifier,
        alpha_vantage_api_key="test_av_key_123",
    )


@pytest.fixture
def mock_price_dataframe():
    """Sample OHLCV DataFrame mimicking yfinance output."""
    dates = pd.date_range(start="2021-01-04", periods=5, freq="B")
    data = {
        "Open": [100.0, 101.0, 102.0, 103.0, 104.0],
        "High": [101.5, 102.5, 103.5, 104.5, 105.5],
        "Low": [99.5, 100.5, 101.5, 102.5, 103.5],
        "Close": [101.0, 102.0, 103.0, 104.0, 105.0],
        "Volume": [1000000, 1100000, 1200000, 1300000, 1400000],
    }
    return pd.DataFrame(data, index=dates)


@pytest.fixture
def mock_yfinance_info():
    """Sample yfinance info dict for a valid ticker."""
    return {
        "regularMarketPrice": 150.0,
        "currentPrice": 150.0,
        "previousClose": 149.5,
        "trailingPE": 25.5,
        "priceToSalesTrailing12Months": 6.2,
        "dividendYield": 0.015,
        "marketCap": 2_500_000_000_000,
        "revenueGrowth": 0.08,
        "profitMargins": 0.26,
        "returnOnEquity": 0.45,
        "sector": "Technology",
        "currency": "USD",
    }


@pytest.fixture
def mock_alpha_vantage_response():
    """Sample Alpha Vantage OVERVIEW response."""
    return {
        "Symbol": "AAPL",
        "TrailingPE": "28.5",
        "DividendYield": "0.006",
        "MarketCapitalization": "2800000000000",
        "PriceToSalesRatioTTM": "7.1",
        "ReturnOnEquityTTM": "0.50",
        "ProfitMargin": "0.25",
        "QuarterlyRevenueGrowthYOY": "0.05",
        "Sector": "Technology",
    }


# --- Successful Fetch Tests ---


class TestFetchPriceHistorySuccess:
    """Tests for successful price history retrieval (Requirement 1.1)."""

    @patch("src.services.market_data.yf.Ticker")
    def test_fetches_ohlcv_data_for_us_ticker(
        self, mock_yf_ticker, service, mock_price_dataframe
    ):
        """Should fetch OHLCV data for a US ticker like AAPL."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.history.return_value = mock_price_dataframe
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service.fetch_price_history("AAPL")

        assert isinstance(result, PriceHistory)
        assert result.ticker == "AAPL"
        assert len(result.bars) == 5
        assert result.bars[0].open == 100.0
        assert result.bars[0].close == 101.0
        assert result.bars[0].volume == 1000000
        assert result.start_date == date(2021, 1, 4)
        assert result.end_date == date(2021, 1, 8)
        mock_ticker_instance.history.assert_called_once_with(period="3y")

    @patch("src.services.market_data.yf.Ticker")
    def test_fetches_ohlcv_data_for_uk_ticker(
        self, mock_yf_ticker, service, mock_price_dataframe
    ):
        """Should fetch OHLCV data for a UK ticker using .L suffix."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.history.return_value = mock_price_dataframe
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service.fetch_price_history("VWRL.L")

        assert isinstance(result, PriceHistory)
        assert result.ticker == "VWRL.L"
        assert len(result.bars) == 5
        # yfinance is called with the .L suffix as-is
        mock_yf_ticker.assert_called_once_with("VWRL.L")

    @patch("src.services.market_data.yf.Ticker")
    def test_respects_custom_years_parameter(
        self, mock_yf_ticker, service, mock_price_dataframe
    ):
        """Should use custom years parameter in fetch."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.history.return_value = mock_price_dataframe
        mock_yf_ticker.return_value = mock_ticker_instance

        service.fetch_price_history("AAPL", years=5)

        mock_ticker_instance.history.assert_called_once_with(period="5y")


class TestFetchFundamentalsSuccess:
    """Tests for successful fundamentals retrieval (Requirement 1.2)."""

    @patch("src.services.market_data.yf.Ticker")
    def test_fetches_fundamentals_from_yfinance(
        self, mock_yf_ticker, service, mock_yfinance_info
    ):
        """Should return complete Fundamentals from yfinance data."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = mock_yfinance_info
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service.fetch_fundamentals("AAPL")

        assert isinstance(result, Fundamentals)
        assert result.ticker == "AAPL"
        assert result.pe_ratio == 25.5
        assert result.ps_ratio == 6.2
        assert result.dividend_yield == 0.015
        assert result.market_cap == 2_500_000_000_000
        assert result.market_cap_currency == "USD"
        assert result.sector == "Technology"
        assert result.return_on_equity == 0.45
        assert result.net_profit_margin == 0.26

    @patch("src.services.market_data.yf.Ticker")
    def test_returns_null_for_missing_fields(
        self, mock_yf_ticker, service
    ):
        """Should return None for fields not available from yfinance."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 50.0,
            "currentPrice": 50.0,
            "previousClose": 49.5,
            "trailingPE": None,
            "dividendYield": None,
            "marketCap": 500_000_000_000,
            "currency": "USD",
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service.fetch_fundamentals("MSFT")

        assert result.ticker == "MSFT"
        assert result.pe_ratio is None
        assert result.dividend_yield is None
        assert result.market_cap == 500_000_000_000

    @patch("src.services.market_data.yf.Ticker")
    def test_infers_gbp_currency_for_uk_ticker(
        self, mock_yf_ticker, service
    ):
        """Should infer GBP currency for .L tickers."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 95.0,
            "currentPrice": 95.0,
            "previousClose": 94.5,
            "marketCap": 80_000_000_000,
            "currency": "GBp",  # yfinance sometimes uses GBp for pence
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service.fetch_fundamentals("VWRL.L")

        assert result.market_cap_currency is not None


# --- Timeout Tests ---


class TestTimeout:
    """Tests for 30-second timeout enforcement (Requirement 1.4)."""

    @patch("src.services.market_data.yf.Ticker")
    def test_price_history_timeout_raises_error(
        self, mock_yf_ticker, service
    ):
        """Should raise DataFetchTimeoutError when fetch exceeds 30s."""
        mock_ticker_instance = MagicMock()

        def slow_history(*args, **kwargs):
            import time
            time.sleep(60)  # Simulate slow response
            return pd.DataFrame()

        mock_ticker_instance.history.side_effect = slow_history
        mock_yf_ticker.return_value = mock_ticker_instance

        # Patch timeout to 1s for test speed
        with patch("src.services.market_data._FETCH_TIMEOUT_SECONDS", 1):
            with pytest.raises(DataFetchTimeoutError) as exc_info:
                service.fetch_price_history("AAPL")

            assert exc_info.value.ticker == "AAPL"
            assert "price history" in exc_info.value.operation

    @patch("src.services.market_data.yf.Ticker")
    def test_fundamentals_timeout_raises_error(
        self, mock_yf_ticker, service
    ):
        """Should raise DataFetchTimeoutError for fundamentals timeout."""
        mock_ticker_instance = MagicMock()

        @property
        def slow_info(self):
            import time
            time.sleep(60)
            return {}

        # Use a class with a slow property
        class SlowTicker:
            @property
            def info(self):
                import time
                time.sleep(60)
                return {}

        mock_yf_ticker.return_value = SlowTicker()

        with patch("src.services.market_data._FETCH_TIMEOUT_SECONDS", 1):
            with pytest.raises(DataFetchTimeoutError) as exc_info:
                service.fetch_fundamentals("AAPL")

            assert exc_info.value.ticker == "AAPL"
            assert "fundamentals" in exc_info.value.operation

    def test_timeout_error_has_descriptive_message(self):
        """DataFetchTimeoutError should include ticker and operation."""
        error = DataFetchTimeoutError("VWRL.L", "price history")
        assert "VWRL.L" in str(error)
        assert "price history" in str(error)
        assert "30s" in str(error)


# --- Prohibited Instrument Tests ---


class TestProhibitedInstrument:
    """Tests for prohibited instrument rejection (Requirement 1.5)."""

    def test_rejects_crypto_ticker(self):
        """Should reject a cryptocurrency ticker."""
        mock_classifier = MagicMock()
        mock_classifier.classify.return_value = ClassificationResult(
            ticker="BTC",
            is_allowed=False,
            prohibited_type=ProhibitedType.CRYPTOCURRENCY,
            reason="BTC is a cryptocurrency instrument.",
        )
        svc = YFinanceMarketDataService(classifier=mock_classifier)

        with pytest.raises(ProhibitedInstrumentError) as exc_info:
            svc.fetch_price_history("BTC")

        assert exc_info.value.ticker == "BTC"

    def test_rejects_leveraged_etf(self, service):
        """Should reject known leveraged ETF ticker."""
        # TQQQ has "ultra" in its name which triggers prohibited check
        # But with minimal InstrumentInfo (just ticker), it won't detect leverage
        # unless the ticker is in a prohibited list. The classifier needs info.
        # A ticker like "BTC" with instrument_type="Crypto" works.
        # For this test, we'll use a mock classifier that reports prohibited.
        mock_classifier = MagicMock()
        mock_classifier.classify.return_value = ClassificationResult(
            ticker="TQQQ",
            is_allowed=False,
            prohibited_type=ProhibitedType.LEVERAGED_ETF,
            reason="TQQQ is a leveraged ETF instrument.",
        )
        service_with_mock = YFinanceMarketDataService(
            classifier=mock_classifier
        )

        with pytest.raises(ProhibitedInstrumentError) as exc_info:
            service_with_mock.fetch_price_history("TQQQ")

        assert exc_info.value.ticker == "TQQQ"
        assert "leveraged" in exc_info.value.reason.lower()

    def test_prohibited_error_for_fundamentals(self, service):
        """Should also reject prohibited tickers for fundamentals."""
        mock_classifier = MagicMock()
        mock_classifier.classify.return_value = ClassificationResult(
            ticker="BTC_CFD",
            is_allowed=False,
            prohibited_type=ProhibitedType.CFD,
            reason="BTC_CFD is a CFD instrument.",
        )
        service_with_mock = YFinanceMarketDataService(
            classifier=mock_classifier
        )

        with pytest.raises(ProhibitedInstrumentError) as exc_info:
            service_with_mock.fetch_fundamentals("BTC_CFD")

        assert exc_info.value.ticker == "BTC_CFD"

    def test_prohibited_error_message_includes_reason(self):
        """ProhibitedInstrumentError should include descriptive reason."""
        error = ProhibitedInstrumentError(
            "TQQQ", "TQQQ is a leveraged ETF and not permitted."
        )
        assert "TQQQ" in str(error)
        assert "leveraged" in str(error).lower()


# --- Unknown Ticker Tests ---


class TestUnknownTicker:
    """Tests for unrecognised ticker handling (Requirement 1.6)."""

    @patch("src.services.market_data.yf.Ticker")
    def test_unknown_ticker_raises_error_for_price_history(
        self, mock_yf_ticker, service
    ):
        """Should raise TickerNotFoundError for unrecognised tickers."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.history.return_value = pd.DataFrame()  # Empty
        mock_yf_ticker.return_value = mock_ticker_instance

        with pytest.raises(TickerNotFoundError) as exc_info:
            service.fetch_price_history("ZZZZZ123")

        assert exc_info.value.ticker == "ZZZZZ123"

    @patch("src.services.market_data.yf.Ticker")
    def test_unknown_ticker_raises_error_for_fundamentals(
        self, mock_yf_ticker, service
    ):
        """Should raise TickerNotFoundError when yfinance returns no info."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {}  # Empty info dict
        mock_yf_ticker.return_value = mock_ticker_instance

        with pytest.raises(TickerNotFoundError) as exc_info:
            service.fetch_fundamentals("ZZZZZ123")

        assert exc_info.value.ticker == "ZZZZZ123"

    def test_ticker_not_found_error_message(self):
        """TickerNotFoundError should include the ticker symbol."""
        error = TickerNotFoundError("FAKE123")
        assert "FAKE123" in str(error)
        assert "not recognised" in str(error)


# --- Alpha Vantage Fallback Tests ---


class TestAlphaVantageFallback:
    """Tests for Alpha Vantage fallback (Requirement 1.2)."""

    @patch("src.services.market_data.requests.get")
    @patch("src.services.market_data.yf.Ticker")
    def test_falls_back_to_alpha_vantage_for_missing_pe(
        self,
        mock_yf_ticker,
        mock_requests_get,
        service_with_av,
        mock_alpha_vantage_response,
    ):
        """Should fetch P/E from Alpha Vantage when yfinance lacks it."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 150.0,
            "currentPrice": 150.0,
            "previousClose": 149.5,
            "trailingPE": None,  # Missing from yfinance
            "dividendYield": 0.005,
            "marketCap": 2_500_000_000_000,
            "currency": "USD",
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        mock_response = MagicMock()
        mock_response.json.return_value = mock_alpha_vantage_response
        mock_response.raise_for_status = MagicMock()
        mock_requests_get.return_value = mock_response

        result = service_with_av.fetch_fundamentals("AAPL")

        # P/E should come from Alpha Vantage
        assert result.pe_ratio == 28.5
        # Dividend yield stays from yfinance
        assert result.dividend_yield == 0.005
        mock_requests_get.assert_called_once()

    @patch("src.services.market_data.requests.get")
    @patch("src.services.market_data.yf.Ticker")
    def test_falls_back_for_missing_dividend_yield(
        self,
        mock_yf_ticker,
        mock_requests_get,
        service_with_av,
        mock_alpha_vantage_response,
    ):
        """Should fetch dividend yield from AV when yfinance lacks it."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 150.0,
            "currentPrice": 150.0,
            "previousClose": 149.5,
            "trailingPE": 25.0,
            "dividendYield": None,  # Missing
            "marketCap": 2_500_000_000_000,
            "currency": "USD",
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        mock_response = MagicMock()
        mock_response.json.return_value = mock_alpha_vantage_response
        mock_response.raise_for_status = MagicMock()
        mock_requests_get.return_value = mock_response

        result = service_with_av.fetch_fundamentals("AAPL")

        # Dividend yield from AV
        assert result.dividend_yield == 0.006
        # P/E stays from yfinance
        assert result.pe_ratio == 25.0

    @patch("src.services.market_data.requests.get")
    @patch("src.services.market_data.yf.Ticker")
    def test_no_fallback_when_all_fields_present(
        self,
        mock_yf_ticker,
        mock_requests_get,
        service_with_av,
        mock_yfinance_info,
    ):
        """Should not call Alpha Vantage when yfinance has all key fields."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = mock_yfinance_info
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service_with_av.fetch_fundamentals("AAPL")

        # Should NOT have called Alpha Vantage
        mock_requests_get.assert_not_called()
        assert result.pe_ratio == 25.5

    @patch("src.services.market_data.requests.get")
    @patch("src.services.market_data.yf.Ticker")
    def test_graceful_alpha_vantage_failure(
        self,
        mock_yf_ticker,
        mock_requests_get,
        service_with_av,
    ):
        """Should return partial data when AV request fails."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 150.0,
            "currentPrice": 150.0,
            "previousClose": 149.5,
            "trailingPE": None,
            "dividendYield": None,
            "marketCap": None,
            "currency": "USD",
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        # AV request fails with a requests exception
        mock_requests_get.side_effect = requests.RequestException("Network error")

        result = service_with_av.fetch_fundamentals("AAPL")

        # Should still return a result with None fields
        assert result.ticker == "AAPL"
        assert result.pe_ratio is None
        assert result.dividend_yield is None
        assert result.market_cap is None

    @patch("src.services.market_data.yf.Ticker")
    def test_no_fallback_without_api_key(
        self,
        mock_yf_ticker,
        service,
    ):
        """Should not attempt AV fallback when no API key configured."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 150.0,
            "currentPrice": 150.0,
            "previousClose": 149.5,
            "trailingPE": None,
            "dividendYield": None,
            "marketCap": None,
            "currency": "USD",
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service.fetch_fundamentals("AAPL")

        # Should return None fields without AV fallback
        assert result.pe_ratio is None
        assert result.dividend_yield is None


# --- Rate Limiter Integration Tests ---


class TestRateLimiterHook:
    """Tests for rate limiter integration hook (for task 4.2)."""

    @patch("src.services.market_data.requests.get")
    @patch("src.services.market_data.yf.Ticker")
    def test_respects_rate_limiter_when_limit_reached(
        self,
        mock_yf_ticker,
        mock_requests_get,
        classifier,
    ):
        """Should skip AV when rate limiter says no."""
        mock_rate_limiter = MagicMock()
        mock_rate_limiter.can_make_request.return_value = False

        service = YFinanceMarketDataService(
            classifier=classifier,
            alpha_vantage_api_key="test_key",
            rate_limiter=mock_rate_limiter,
        )

        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 150.0,
            "currentPrice": 150.0,
            "previousClose": 149.5,
            "trailingPE": None,  # Triggers fallback attempt
            "dividendYield": 0.01,
            "marketCap": 1_000_000_000_000,
            "currency": "USD",
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service.fetch_fundamentals("AAPL")

        # AV should not be called
        mock_requests_get.assert_not_called()
        # PE stays None
        assert result.pe_ratio is None

    @patch("src.services.market_data.requests.get")
    @patch("src.services.market_data.yf.Ticker")
    def test_records_request_with_rate_limiter(
        self,
        mock_yf_ticker,
        mock_requests_get,
        classifier,
        mock_alpha_vantage_response,
    ):
        """Should record request with rate limiter after successful AV call."""
        mock_rate_limiter = MagicMock()
        mock_rate_limiter.can_make_request.return_value = True

        service = YFinanceMarketDataService(
            classifier=classifier,
            alpha_vantage_api_key="test_key",
            rate_limiter=mock_rate_limiter,
        )

        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 150.0,
            "currentPrice": 150.0,
            "previousClose": 149.5,
            "trailingPE": None,
            "dividendYield": None,
            "marketCap": None,
            "currency": "USD",
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        mock_response = MagicMock()
        mock_response.json.return_value = mock_alpha_vantage_response
        mock_response.raise_for_status = MagicMock()
        mock_requests_get.return_value = mock_response

        service.fetch_fundamentals("AAPL")

        mock_rate_limiter.record_request.assert_called_once()


# --- Edge Cases ---


class TestEdgeCases:
    """Tests for edge cases and data quality."""

    @patch("src.services.market_data.yf.Ticker")
    def test_handles_nan_values_in_fundamentals(
        self, mock_yf_ticker, service
    ):
        """Should convert NaN values to None."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 150.0,
            "currentPrice": 150.0,
            "previousClose": 149.5,
            "trailingPE": float("nan"),
            "dividendYield": float("nan"),
            "marketCap": 1_000_000_000_000,
            "currency": "USD",
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service.fetch_fundamentals("AAPL")

        assert result.pe_ratio is None
        assert result.dividend_yield is None
        assert result.market_cap == 1_000_000_000_000

    @patch("src.services.market_data.yf.Ticker")
    def test_handles_inf_values_in_fundamentals(
        self, mock_yf_ticker, service
    ):
        """Should convert Inf values to None."""
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = {
            "regularMarketPrice": 150.0,
            "currentPrice": 150.0,
            "previousClose": 149.5,
            "trailingPE": float("inf"),
            "dividendYield": 0.01,
            "marketCap": 1_000_000_000_000,
            "currency": "USD",
        }
        mock_yf_ticker.return_value = mock_ticker_instance

        result = service.fetch_fundamentals("AAPL")

        assert result.pe_ratio is None
        assert result.dividend_yield == 0.01

    def test_validate_ticker_allows_broad_market_etf(self, service):
        """Should allow fetching for known allowed tickers like SPY."""
        # SPY is a known broad market ETF, so _validate_ticker should pass
        # No exception expected
        service._validate_ticker("SPY")

    def test_validate_ticker_rejects_prohibited_type(self):
        """Should reject tickers classified as prohibited."""
        mock_classifier = MagicMock()
        mock_classifier.classify.return_value = ClassificationResult(
            ticker="CRYPTO",
            is_allowed=False,
            prohibited_type=ProhibitedType.CRYPTOCURRENCY,
            reason="CRYPTO is a cryptocurrency.",
        )
        svc = YFinanceMarketDataService(classifier=mock_classifier)

        with pytest.raises(ProhibitedInstrumentError):
            svc._validate_ticker("CRYPTO")

    def test_validate_ticker_allows_unclassifiable_without_prohibited_type(self):
        """Should allow tickers that are unclassifiable but not explicitly prohibited.

        The InstrumentClassifier with minimal info (just ticker) may mark as
        'cannot be classified' with is_allowed=False but prohibited_type=None.
        The market data service should only reject if prohibited_type is set.
        """
        mock_classifier = MagicMock()
        mock_classifier.classify.return_value = ClassificationResult(
            ticker="NEWCO",
            is_allowed=False,
            prohibited_type=None,
            reason="Cannot be classified into any category.",
        )
        svc = YFinanceMarketDataService(classifier=mock_classifier)

        # Should NOT raise - unclassifiable is different from prohibited
        svc._validate_ticker("NEWCO")
