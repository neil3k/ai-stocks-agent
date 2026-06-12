"""Market Data Service: abstract interface and yfinance implementation.

Fetches price history and fundamentals from yfinance (primary) and
Alpha Vantage (fallback). Validates tickers against InstrumentClassifier
before fetching. Enforces 30-second timeout on all network calls.

Requirements: 1.1, 1.2, 1.4, 1.5, 1.6
"""

import concurrent.futures
import logging
from abc import ABC, abstractmethod
from datetime import date, datetime, timezone
from typing import Optional

import requests
import yfinance as yf

from src.models.instrument import InstrumentInfo
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.services.instrument_classifier import InstrumentClassifier

logger = logging.getLogger(__name__)

# Timeout for all network operations (seconds)
_FETCH_TIMEOUT_SECONDS: int = 30


# --- Custom Exceptions ---


class TickerNotFoundError(Exception):
    """Raised when a ticker symbol is not recognised by data providers."""

    def __init__(self, ticker: str):
        self.ticker = ticker
        super().__init__(
            f"Ticker '{ticker}' is not recognised by any market data provider."
        )


class ProhibitedInstrumentError(Exception):
    """Raised when a ticker is classified as a prohibited instrument."""

    def __init__(self, ticker: str, reason: str):
        self.ticker = ticker
        self.reason = reason
        super().__init__(
            f"Ticker '{ticker}' is a prohibited instrument: {reason}"
        )


class DataFetchTimeoutError(Exception):
    """Raised when market data cannot be retrieved within the timeout."""

    def __init__(self, ticker: str, operation: str):
        self.ticker = ticker
        self.operation = operation
        super().__init__(
            f"Timed out after {_FETCH_TIMEOUT_SECONDS}s fetching {operation} "
            f"for ticker '{ticker}'."
        )


# --- Abstract Interface ---


class MarketDataService(ABC):
    """Fetches price history and fundamentals from market data providers.

    Primary source: yfinance
    Fallback source: Alpha Vantage (limited to 25 requests/day)
    """

    @abstractmethod
    def fetch_price_history(self, ticker: str, years: int = 3) -> PriceHistory:
        """Fetch daily OHLCV data for a ticker.

        Args:
            ticker: Standard ticker symbol (e.g. "AAPL", "VWRL.L").
            years: Number of years of history to fetch (default 3).

        Returns:
            PriceHistory with daily OHLCV bars.

        Raises:
            TickerNotFoundError: If the ticker is not recognised.
            ProhibitedInstrumentError: If the ticker is a prohibited instrument.
            DataFetchTimeoutError: If data cannot be retrieved within 30 seconds.
        """
        ...

    @abstractmethod
    def fetch_fundamentals(self, ticker: str) -> Fundamentals:
        """Fetch fundamental data for a ticker.

        Retrieves P/E, dividend yield, market cap from yfinance.
        Falls back to Alpha Vantage if yfinance returns incomplete data.
        Returns None for individual fields not available from either source.

        Args:
            ticker: Standard ticker symbol.

        Returns:
            Fundamentals model with available data fields populated.

        Raises:
            TickerNotFoundError: If the ticker is not recognised.
            ProhibitedInstrumentError: If the ticker is a prohibited instrument.
            DataFetchTimeoutError: If data cannot be retrieved within 30 seconds.
        """
        ...


# --- Concrete Implementation ---


class YFinanceMarketDataService(MarketDataService):
    """Concrete MarketDataService using yfinance and Alpha Vantage.

    Fetches daily OHLCV price history and fundamentals from yfinance.
    Falls back to Alpha Vantage for fundamentals when yfinance data
    is incomplete. Enforces a 30-second timeout on all network calls.
    Validates tickers against InstrumentClassifier before fetching.
    """

    def __init__(
        self,
        classifier: InstrumentClassifier,
        alpha_vantage_api_key: Optional[str] = None,
        rate_limiter=None,
    ):
        """Initialise the market data service.

        Args:
            classifier: InstrumentClassifier for validating tickers.
            alpha_vantage_api_key: API key for Alpha Vantage fallback.
            rate_limiter: Optional rate limiter for Alpha Vantage requests.
                Will be implemented in task 4.2.
        """
        self._classifier = classifier
        self._alpha_vantage_api_key = alpha_vantage_api_key
        self._rate_limiter = rate_limiter

    def fetch_price_history(self, ticker: str, years: int = 3) -> PriceHistory:
        """Fetch daily OHLCV data using yfinance.

        Uses LSE suffix format for UK securities (e.g. "VWRL.L") and
        standard tickers for US securities. Fetches at least 3 years
        or all available history.

        Args:
            ticker: Standard ticker symbol.
            years: Number of years of history (default 3).

        Returns:
            PriceHistory with daily OHLCV bars.

        Raises:
            TickerNotFoundError: If the ticker is not recognised.
            ProhibitedInstrumentError: If the ticker is prohibited.
            DataFetchTimeoutError: If fetch exceeds 30 seconds.
        """
        self._validate_ticker(ticker)

        try:
            df = self._fetch_with_timeout(
                self._do_fetch_price_history,
                ticker,
                years,
                operation="price history",
            )
        except DataFetchTimeoutError:
            raise
        except Exception as e:
            logger.error(f"Error fetching price history for {ticker}: {e}")
            raise TickerNotFoundError(ticker) from e

        if df is None or df.empty:
            raise TickerNotFoundError(ticker)

        bars: list[OHLCVBar] = []
        for idx, row in df.iterrows():
            bar_date = idx.date() if hasattr(idx, "date") else idx
            bars.append(
                OHLCVBar(
                    date=bar_date,
                    open=float(row["Open"]),
                    high=float(row["High"]),
                    low=float(row["Low"]),
                    close=float(row["Close"]),
                    volume=int(row["Volume"]),
                )
            )

        if not bars:
            raise TickerNotFoundError(ticker)

        return PriceHistory(
            ticker=ticker,
            bars=bars,
            start_date=bars[0].date,
            end_date=bars[-1].date,
        )

    def fetch_fundamentals(self, ticker: str) -> Fundamentals:
        """Fetch fundamentals from yfinance, fallback to Alpha Vantage.

        Retrieves P/E, dividend yield, market cap from yfinance. If any
        field is missing from yfinance, attempts Alpha Vantage OVERVIEW
        endpoint as fallback.

        Args:
            ticker: Standard ticker symbol.

        Returns:
            Fundamentals model with available fields populated.

        Raises:
            TickerNotFoundError: If the ticker is not recognised.
            ProhibitedInstrumentError: If the ticker is prohibited.
            DataFetchTimeoutError: If fetch exceeds 30 seconds.
        """
        self._validate_ticker(ticker)

        try:
            info = self._fetch_with_timeout(
                self._do_fetch_yfinance_info,
                ticker,
                operation="fundamentals",
            )
        except DataFetchTimeoutError:
            raise
        except Exception as e:
            logger.error(f"Error fetching fundamentals for {ticker}: {e}")
            raise TickerNotFoundError(ticker) from e

        if info is None:
            raise TickerNotFoundError(ticker)

        # Extract fundamentals from yfinance info dict
        pe_ratio = info.get("trailingPE")
        ps_ratio = info.get("priceToSalesTrailing12Months")
        dividend_yield = info.get("dividendYield")
        market_cap = info.get("marketCap")
        revenue_growth_3y = info.get("revenueGrowth")
        net_profit_margin = info.get("profitMargins")
        return_on_equity = info.get("returnOnEquity")
        sector = info.get("sector")

        # Determine currency from exchange/ticker
        market_cap_currency = self._infer_currency(ticker, info)

        # Check if we need Alpha Vantage fallback for key fields
        needs_fallback = (
            pe_ratio is None
            or dividend_yield is None
            or market_cap is None
        )

        if needs_fallback and self._alpha_vantage_api_key:
            av_data = self._fetch_alpha_vantage_overview(ticker)
            if av_data:
                if pe_ratio is None:
                    pe_ratio = av_data.get("pe_ratio")
                if dividend_yield is None:
                    dividend_yield = av_data.get("dividend_yield")
                if market_cap is None:
                    market_cap = av_data.get("market_cap")
                    if market_cap is not None and market_cap_currency is None:
                        market_cap_currency = "USD"  # AV reports in USD
                if ps_ratio is None:
                    ps_ratio = av_data.get("ps_ratio")
                if revenue_growth_3y is None:
                    revenue_growth_3y = av_data.get("revenue_growth_3y")
                if net_profit_margin is None:
                    net_profit_margin = av_data.get("net_profit_margin")
                if return_on_equity is None:
                    return_on_equity = av_data.get("return_on_equity")
                if sector is None:
                    sector = av_data.get("sector")

        return Fundamentals(
            ticker=ticker,
            pe_ratio=self._safe_float(pe_ratio),
            ps_ratio=self._safe_float(ps_ratio),
            dividend_yield=self._safe_float(dividend_yield),
            market_cap=self._safe_float(market_cap),
            market_cap_currency=market_cap_currency,
            revenue_growth_3y=self._safe_float(revenue_growth_3y),
            net_profit_margin=self._safe_float(net_profit_margin),
            return_on_equity=self._safe_float(return_on_equity),
            sector=sector,
        )

    # --- Private Methods ---

    def _validate_ticker(self, ticker: str) -> None:
        """Validate ticker against InstrumentClassifier.

        Builds minimal InstrumentInfo from the ticker and checks if
        the instrument is prohibited.

        Raises:
            ProhibitedInstrumentError: If the ticker is prohibited.
        """
        instrument_info = InstrumentInfo(ticker=ticker)
        result = self._classifier.classify(instrument_info)
        if not result.is_allowed and result.prohibited_type is not None:
            raise ProhibitedInstrumentError(ticker, result.reason)

    def _fetch_with_timeout(self, fn, *args, operation: str = "data"):
        """Execute a function with a 30-second timeout.

        Uses a thread pool to enforce timeout on blocking I/O.

        Args:
            fn: The function to execute.
            *args: Arguments to pass to the function.
            operation: Description of the operation (for error messages).

        Returns:
            The result of the function call.

        Raises:
            DataFetchTimeoutError: If the function doesn't complete
                within 30 seconds.
        """
        ticker = args[0] if args else "unknown"
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(fn, *args)
            try:
                return future.result(timeout=_FETCH_TIMEOUT_SECONDS)
            except concurrent.futures.TimeoutError:
                raise DataFetchTimeoutError(ticker, operation)

    def _do_fetch_price_history(self, ticker: str, years: int):
        """Fetch price history DataFrame from yfinance."""
        yf_ticker = yf.Ticker(ticker)
        period = f"{years}y"
        df = yf_ticker.history(period=period)
        return df

    def _do_fetch_yfinance_info(self, ticker: str) -> Optional[dict]:
        """Fetch info dict from yfinance.

        Returns None if the ticker doesn't exist or has no data.
        """
        yf_ticker = yf.Ticker(ticker)
        info = yf_ticker.info

        # yfinance returns a dict with minimal keys for invalid tickers
        if not info or info.get("regularMarketPrice") is None:
            # Some valid tickers may not have regularMarketPrice, check others
            if (
                info.get("currentPrice") is None
                and info.get("previousClose") is None
                and info.get("marketCap") is None
            ):
                return None

        return info

    def _fetch_alpha_vantage_overview(self, ticker: str) -> Optional[dict]:
        """Fetch company overview from Alpha Vantage.

        Returns a dict with normalised keys or None on failure.
        Respects rate limiter if configured.
        """
        if not self._alpha_vantage_api_key:
            return None

        # Check rate limiter (hook for task 4.2)
        if self._rate_limiter is not None:
            if not self._rate_limiter.can_make_request():
                logger.warning(
                    "Alpha Vantage rate limit reached; skipping fallback."
                )
                return None

        # Strip exchange suffixes for Alpha Vantage (e.g. ".L")
        av_ticker = ticker.split(".")[0] if "." in ticker else ticker

        url = "https://www.alphavantage.co/query"
        params = {
            "function": "OVERVIEW",
            "symbol": av_ticker,
            "apikey": self._alpha_vantage_api_key,
        }

        try:
            response = requests.get(
                url, params=params, timeout=_FETCH_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError) as e:
            logger.warning(
                f"Alpha Vantage request failed for {ticker}: {e}"
            )
            return None

        # Record the request with rate limiter
        if self._rate_limiter is not None:
            self._rate_limiter.record_request()

        # Alpha Vantage returns an empty dict or error message for bad tickers
        if not data or "Symbol" not in data:
            return None

        return self._parse_alpha_vantage_overview(data)

    def _parse_alpha_vantage_overview(self, data: dict) -> dict:
        """Parse Alpha Vantage OVERVIEW response into normalised fields."""
        result = {}

        pe_str = data.get("TrailingPE")
        if pe_str and pe_str != "None" and pe_str != "-":
            try:
                result["pe_ratio"] = float(pe_str)
            except (ValueError, TypeError):
                pass

        div_yield_str = data.get("DividendYield")
        if div_yield_str and div_yield_str != "None" and div_yield_str != "0":
            try:
                result["dividend_yield"] = float(div_yield_str)
            except (ValueError, TypeError):
                pass

        market_cap_str = data.get("MarketCapitalization")
        if market_cap_str and market_cap_str != "None":
            try:
                result["market_cap"] = float(market_cap_str)
            except (ValueError, TypeError):
                pass

        ps_str = data.get("PriceToSalesRatioTTM")
        if ps_str and ps_str != "None" and ps_str != "-":
            try:
                result["ps_ratio"] = float(ps_str)
            except (ValueError, TypeError):
                pass

        roe_str = data.get("ReturnOnEquityTTM")
        if roe_str and roe_str != "None" and roe_str != "-":
            try:
                result["return_on_equity"] = float(roe_str)
            except (ValueError, TypeError):
                pass

        margin_str = data.get("ProfitMargin")
        if margin_str and margin_str != "None" and margin_str != "-":
            try:
                result["net_profit_margin"] = float(margin_str)
            except (ValueError, TypeError):
                pass

        rev_growth_str = data.get("QuarterlyRevenueGrowthYOY")
        if rev_growth_str and rev_growth_str != "None" and rev_growth_str != "-":
            try:
                result["revenue_growth_3y"] = float(rev_growth_str)
            except (ValueError, TypeError):
                pass

        sector = data.get("Sector")
        if sector and sector != "None":
            result["sector"] = sector

        return result

    def _infer_currency(self, ticker: str, info: dict) -> Optional[str]:
        """Infer market cap currency from ticker and yfinance info."""
        # Check yfinance currency field
        currency = info.get("currency")
        if currency:
            if currency.upper() == "GBP" or currency.upper() == "GBX":
                return "GBP"
            elif currency.upper() == "USD":
                return "USD"
            return currency.upper()

        # Infer from ticker suffix
        if ticker.endswith(".L"):
            return "GBP"

        # Default to USD for US tickers
        return "USD"

    @staticmethod
    def _safe_float(value) -> Optional[float]:
        """Convert value to float, returning None for invalid values."""
        if value is None:
            return None
        try:
            result = float(value)
            # NaN and Inf are not useful
            if result != result or result == float("inf") or result == float("-inf"):
                return None
            return result
        except (ValueError, TypeError):
            return None
