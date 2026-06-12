"""Unit tests for the api-market-trends Lambda handler.

Tests cover: successful response structure, missing ticker (400),
unknown ticker (404), prohibited instrument (400), timeout (504),
moving average and RSI computation, and sector performance.

Requirements: 18.8
"""

import json
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from src.handlers.api_market_trends import (
    _compute_moving_averages,
    _compute_rsi,
    _get_sector_performance,
    handler,
)
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.services.market_data import (
    DataFetchTimeoutError,
    ProhibitedInstrumentError,
    TickerNotFoundError,
)


# --- Fixtures ---


def _make_price_history(ticker: str = "AAPL", num_bars: int = 250) -> PriceHistory:
    """Create a synthetic PriceHistory with the specified number of bars."""
    bars = []
    base_price = 100.0
    for i in range(num_bars):
        d = date(2023, 1, 2)
        # Increment by roughly one day per bar
        day_offset = i
        bar_date = date.fromordinal(d.toordinal() + day_offset)
        price = base_price + (i * 0.1)
        bars.append(
            OHLCVBar(
                date=bar_date,
                open=price - 0.5,
                high=price + 1.0,
                low=price - 1.0,
                close=price,
                volume=100000 + i * 1000,
            )
        )
    return PriceHistory(
        ticker=ticker,
        bars=bars,
        start_date=bars[0].date,
        end_date=bars[-1].date,
    )


def _make_fundamentals(ticker: str = "AAPL") -> Fundamentals:
    """Create a Fundamentals instance with sector info."""
    return Fundamentals(
        ticker=ticker,
        pe_ratio=25.0,
        ps_ratio=8.0,
        dividend_yield=0.006,
        market_cap=2_800_000_000_000.0,
        market_cap_currency="USD",
        sector="Technology",
    )


def _make_event(ticker: str | None = "AAPL") -> dict:
    """Create an API Gateway event with the given ticker in path params."""
    event = {
        "httpMethod": "GET",
        "pathParameters": {"ticker": ticker} if ticker is not None else None,
        "queryStringParameters": None,
    }
    return event


# --- Tests: Missing/Invalid Ticker ---


class TestMissingTicker:
    """Tests for missing or empty ticker parameter."""

    def test_missing_path_parameters_returns_400(self):
        """Handler returns 400 when pathParameters is None."""
        event = {"httpMethod": "GET", "pathParameters": None}
        response = handler(event, None)
        assert response["statusCode"] == 400
        body = json.loads(response["body"])
        assert body["error"] == "BAD_REQUEST"

    def test_empty_ticker_returns_400(self):
        """Handler returns 400 when ticker is empty string."""
        event = _make_event("")
        response = handler(event, None)
        assert response["statusCode"] == 400

    def test_whitespace_ticker_returns_400(self):
        """Handler returns 400 when ticker is whitespace only."""
        event = _make_event("   ")
        response = handler(event, None)
        assert response["statusCode"] == 400


# --- Tests: Error Handling ---


class TestErrorHandling:
    """Tests for error handling in the handler."""

    @patch("src.handlers.api_market_trends.YFinanceMarketDataService")
    @patch("src.handlers.api_market_trends.InstrumentClassifier")
    def test_unknown_ticker_returns_404(self, mock_classifier_cls, mock_service_cls):
        """Handler returns 404 for unrecognised ticker."""
        mock_service = MagicMock()
        mock_service.fetch_price_history.side_effect = TickerNotFoundError("XXXX")
        mock_service_cls.return_value = mock_service

        event = _make_event("XXXX")
        response = handler(event, None)

        assert response["statusCode"] == 404
        body = json.loads(response["body"])
        assert body["error"] == "NOT_FOUND"
        assert "XXXX" in body["message"]

    @patch("src.handlers.api_market_trends.YFinanceMarketDataService")
    @patch("src.handlers.api_market_trends.InstrumentClassifier")
    def test_prohibited_instrument_returns_400(self, mock_classifier_cls, mock_service_cls):
        """Handler returns 400 for prohibited instruments."""
        mock_service = MagicMock()
        mock_service.fetch_price_history.side_effect = ProhibitedInstrumentError(
            "BTCUSD", "cryptocurrency"
        )
        mock_service_cls.return_value = mock_service

        event = _make_event("BTCUSD")
        response = handler(event, None)

        assert response["statusCode"] == 400
        body = json.loads(response["body"])
        assert body["error"] == "PROHIBITED_INSTRUMENT"

    @patch("src.handlers.api_market_trends.YFinanceMarketDataService")
    @patch("src.handlers.api_market_trends.InstrumentClassifier")
    def test_timeout_returns_504(self, mock_classifier_cls, mock_service_cls):
        """Handler returns 504 on data fetch timeout."""
        mock_service = MagicMock()
        mock_service.fetch_price_history.side_effect = DataFetchTimeoutError(
            "AAPL", "price history"
        )
        mock_service_cls.return_value = mock_service

        event = _make_event("AAPL")
        response = handler(event, None)

        assert response["statusCode"] == 504
        body = json.loads(response["body"])
        assert body["error"] == "TIMEOUT"

    @patch("src.handlers.api_market_trends.YFinanceMarketDataService")
    @patch("src.handlers.api_market_trends.InstrumentClassifier")
    def test_unexpected_error_returns_500(self, mock_classifier_cls, mock_service_cls):
        """Handler returns 500 on unexpected exceptions."""
        mock_service = MagicMock()
        mock_service.fetch_price_history.side_effect = RuntimeError("unexpected")
        mock_service_cls.return_value = mock_service

        event = _make_event("AAPL")
        response = handler(event, None)

        assert response["statusCode"] == 500
        body = json.loads(response["body"])
        assert body["error"] == "INTERNAL_ERROR"


# --- Tests: Successful Response ---


class TestSuccessfulResponse:
    """Tests for successful market trends response."""

    @patch("src.handlers.api_market_trends.YFinanceMarketDataService")
    @patch("src.handlers.api_market_trends.InstrumentClassifier")
    def test_successful_response_structure(self, mock_classifier_cls, mock_service_cls):
        """Handler returns correct response structure for valid ticker."""
        price_history = _make_price_history("AAPL", num_bars=250)
        fundamentals = _make_fundamentals("AAPL")

        mock_service = MagicMock()
        mock_service.fetch_price_history.return_value = price_history
        mock_service.fetch_fundamentals.return_value = fundamentals
        mock_service_cls.return_value = mock_service

        event = _make_event("AAPL")
        response = handler(event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])

        # Check top-level keys
        assert body["ticker"] == "AAPL"
        assert "price_history" in body
        assert "moving_averages" in body
        assert "rsi_14" in body
        assert "sector_performance" in body

        # Check price_history structure
        assert len(body["price_history"]) == 250
        first_bar = body["price_history"][0]
        assert "date" in first_bar
        assert "open" in first_bar
        assert "high" in first_bar
        assert "low" in first_bar
        assert "close" in first_bar
        assert "volume" in first_bar

        # Check moving_averages structure
        assert "ma50" in body["moving_averages"]
        assert "ma200" in body["moving_averages"]
        # With 250 bars, MA50 should have 201 entries (250 - 50 + 1)
        assert len(body["moving_averages"]["ma50"]) == 201
        # With 250 bars, MA200 should have 51 entries (250 - 200 + 1)
        assert len(body["moving_averages"]["ma200"]) == 51

        # Check MA entry structure
        ma50_entry = body["moving_averages"]["ma50"][0]
        assert "date" in ma50_entry
        assert "value" in ma50_entry
        assert isinstance(ma50_entry["value"], float)

        # Check RSI structure
        assert len(body["rsi_14"]) > 0
        rsi_entry = body["rsi_14"][0]
        assert "date" in rsi_entry
        assert "value" in rsi_entry
        assert 0 <= rsi_entry["value"] <= 100

        # Check sector_performance structure
        assert body["sector_performance"]["sector"] == "Technology"
        assert "ytd_return_pct" in body["sector_performance"]

    @patch("src.handlers.api_market_trends.YFinanceMarketDataService")
    @patch("src.handlers.api_market_trends.InstrumentClassifier")
    def test_ticker_is_uppercased(self, mock_classifier_cls, mock_service_cls):
        """Handler uppercases the ticker parameter."""
        price_history = _make_price_history("AAPL", num_bars=50)

        mock_service = MagicMock()
        mock_service.fetch_price_history.return_value = price_history
        mock_service.fetch_fundamentals.return_value = None
        mock_service_cls.return_value = mock_service

        event = _make_event("aapl")
        response = handler(event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["ticker"] == "AAPL"

    @patch("src.handlers.api_market_trends.YFinanceMarketDataService")
    @patch("src.handlers.api_market_trends.InstrumentClassifier")
    def test_fundamentals_failure_still_returns_200(self, mock_classifier_cls, mock_service_cls):
        """Handler returns 200 even if fundamentals fetch fails."""
        price_history = _make_price_history("AAPL", num_bars=50)

        mock_service = MagicMock()
        mock_service.fetch_price_history.return_value = price_history
        mock_service.fetch_fundamentals.side_effect = RuntimeError("no fundamentals")
        mock_service_cls.return_value = mock_service

        event = _make_event("AAPL")
        response = handler(event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["sector_performance"]["sector"] == "Unknown"

    @patch("src.handlers.api_market_trends.YFinanceMarketDataService")
    @patch("src.handlers.api_market_trends.InstrumentClassifier")
    def test_cors_headers_present(self, mock_classifier_cls, mock_service_cls):
        """All responses include CORS headers."""
        price_history = _make_price_history("AAPL", num_bars=50)

        mock_service = MagicMock()
        mock_service.fetch_price_history.return_value = price_history
        mock_service.fetch_fundamentals.return_value = None
        mock_service_cls.return_value = mock_service

        event = _make_event("AAPL")
        response = handler(event, None)

        assert "Access-Control-Allow-Origin" in response["headers"]
        assert response["headers"]["Content-Type"] == "application/json"


# --- Tests: Technical Indicator Computation ---


class TestTechnicalIndicators:
    """Tests for moving average and RSI computation helpers."""

    def test_compute_moving_averages_with_enough_data(self):
        """MA50 and MA200 computed correctly with sufficient data."""
        import pandas as pd

        n = 250
        closes = pd.Series([100.0 + i for i in range(n)])
        dates = pd.Series([date(2023, 1, 2).toordinal() + i for i in range(n)])
        # Use actual dates
        dates = pd.Series(
            [date.fromordinal(date(2023, 1, 2).toordinal() + i) for i in range(n)]
        )

        result = _compute_moving_averages(closes, dates)
        assert "ma50" in result
        assert "ma200" in result
        assert len(result["ma50"]) == 201  # 250 - 50 + 1
        assert len(result["ma200"]) == 51  # 250 - 200 + 1

    def test_compute_moving_averages_insufficient_data_for_ma200(self):
        """MA200 is empty when fewer than 200 bars provided."""
        import pandas as pd

        n = 100
        closes = pd.Series([100.0 + i for i in range(n)])
        dates = pd.Series(
            [date.fromordinal(date(2023, 1, 2).toordinal() + i) for i in range(n)]
        )

        result = _compute_moving_averages(closes, dates)
        assert len(result["ma50"]) == 51  # 100 - 50 + 1
        assert len(result["ma200"]) == 0

    def test_compute_rsi_values_bounded(self):
        """RSI values are between 0 and 100."""
        import pandas as pd

        n = 100
        # Create some oscillating prices to produce varied RSI
        closes = pd.Series([100.0 + (5 * ((-1) ** i)) + (i * 0.1) for i in range(n)])
        dates = pd.Series(
            [date.fromordinal(date(2023, 1, 2).toordinal() + i) for i in range(n)]
        )

        result = _compute_rsi(closes, dates, period=14)
        assert len(result) > 0
        for entry in result:
            assert 0 <= entry["value"] <= 100

    def test_compute_rsi_with_insufficient_data(self):
        """RSI returns empty list with fewer bars than period."""
        import pandas as pd

        n = 10
        closes = pd.Series([100.0 + i for i in range(n)])
        dates = pd.Series(
            [date.fromordinal(date(2023, 1, 2).toordinal() + i) for i in range(n)]
        )

        result = _compute_rsi(closes, dates, period=14)
        assert result == []

    def test_get_sector_performance_with_fundamentals(self):
        """Sector performance extracted from fundamentals."""
        fundamentals = _make_fundamentals("AAPL")
        result = _get_sector_performance(fundamentals)
        assert result["sector"] == "Technology"

    def test_get_sector_performance_without_fundamentals(self):
        """Sector defaults to 'Unknown' when fundamentals is None."""
        result = _get_sector_performance(None)
        assert result["sector"] == "Unknown"
