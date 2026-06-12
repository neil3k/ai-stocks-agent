"""Lambda handler for GET /market-trends/{ticker}.

Returns price history, moving averages (MA50, MA200), RSI(14),
and sector performance for the specified ticker.

Requirements: 18.8
"""

import logging
from datetime import date
from typing import Any

import pandas as pd

from src.handlers.utils import (
    error_response,
    get_path_parameter,
    retry_on_timeout,
    success_response,
)
from src.services.instrument_classifier import InstrumentClassifier
from src.services.market_data import (
    DataFetchTimeoutError,
    ProhibitedInstrumentError,
    TickerNotFoundError,
    YFinanceMarketDataService,
)

logger = logging.getLogger(__name__)


def _compute_moving_averages(
    closes: pd.Series, dates: pd.Series
) -> dict[str, list[dict[str, Any]]]:
    """Compute MA50 and MA200 from closing prices.

    Args:
        closes: Series of closing prices.
        dates: Series of dates corresponding to closes.

    Returns:
        Dict with ma50 and ma200 lists of {date, value} dicts.
    """
    ma50_series = closes.rolling(window=50, min_periods=50).mean()
    ma200_series = closes.rolling(window=200, min_periods=200).mean()

    ma50 = []
    for i, val in enumerate(ma50_series):
        if pd.notna(val):
            ma50.append({"date": str(dates.iloc[i]), "value": round(float(val), 4)})

    ma200 = []
    for i, val in enumerate(ma200_series):
        if pd.notna(val):
            ma200.append({"date": str(dates.iloc[i]), "value": round(float(val), 4)})

    return {"ma50": ma50, "ma200": ma200}


def _compute_rsi(closes: pd.Series, dates: pd.Series, period: int = 14) -> list[dict[str, Any]]:
    """Compute RSI(14) from closing prices using Wilder's smoothing.

    Args:
        closes: Series of closing prices.
        dates: Series of dates corresponding to closes.
        period: RSI period (default 14).

    Returns:
        List of {date, value} dicts for RSI values.
    """
    delta = closes.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)

    # Use exponential weighted mean (Wilder's smoothing)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss
    rsi = 100.0 - (100.0 / (1.0 + rs))

    result = []
    for i, val in enumerate(rsi):
        if pd.notna(val) and i >= period:
            result.append({"date": str(dates.iloc[i]), "value": round(float(val), 2)})

    return result


def _get_sector_performance(fundamentals) -> dict[str, Any]:
    """Extract sector performance info from fundamentals.

    Args:
        fundamentals: Fundamentals model from MarketDataService.

    Returns:
        Dict with sector name and ytd_return_pct (None if unavailable).
    """
    sector = fundamentals.sector if fundamentals else None
    return {
        "sector": sector or "Unknown",
        "ytd_return_pct": None,  # Would require additional data source
    }


def handler(event: dict, context: Any) -> dict:
    """Lambda handler for GET /market-trends/{ticker}.

    Extracts ticker from path parameters, fetches price history and
    fundamentals, computes MA50, MA200, RSI(14), and returns the
    structured response.

    Args:
        event: API Gateway Lambda proxy event.
        context: Lambda context object.

    Returns:
        API Gateway response dict.
    """
    # Extract ticker from path parameters
    ticker = get_path_parameter(event, "ticker")
    if not ticker:
        return error_response(
            400,
            "BAD_REQUEST",
            "Missing required path parameter: ticker",
        )

    ticker = ticker.strip().upper()
    if not ticker:
        return error_response(
            400,
            "BAD_REQUEST",
            "Ticker parameter cannot be empty",
        )

    logger.info(f"Fetching market trends for ticker: {ticker}")

    # Initialise services
    classifier = InstrumentClassifier()
    market_data_service = YFinanceMarketDataService(
        classifier=classifier,
        alpha_vantage_api_key=None,
    )

    # Fetch price history with retry logic
    try:
        price_history = retry_on_timeout(
            lambda: market_data_service.fetch_price_history(ticker, years=3),
            retryable_exceptions=(DataFetchTimeoutError,),
        )
    except TickerNotFoundError:
        return error_response(
            404,
            "NOT_FOUND",
            f"Ticker '{ticker}' is not recognised by any market data provider.",
        )
    except ProhibitedInstrumentError as e:
        return error_response(
            400,
            "PROHIBITED_INSTRUMENT",
            f"Ticker '{ticker}' is a prohibited instrument: {e.reason}",
        )
    except DataFetchTimeoutError:
        return error_response(
            504,
            "TIMEOUT",
            f"Timed out fetching market data for ticker '{ticker}'.",
        )
    except Exception as e:
        logger.error(f"Unexpected error fetching price history for {ticker}: {e}")
        return error_response(
            500,
            "INTERNAL_ERROR",
            "An unexpected error occurred while fetching market data.",
        )

    # Fetch fundamentals (non-critical, used for sector info)
    fundamentals = None
    try:
        fundamentals = retry_on_timeout(
            lambda: market_data_service.fetch_fundamentals(ticker),
            retryable_exceptions=(DataFetchTimeoutError,),
        )
    except Exception as e:
        logger.warning(f"Could not fetch fundamentals for {ticker}: {e}")

    # Build price history response
    price_history_data = [
        {
            "date": str(bar.date),
            "open": round(bar.open, 4),
            "high": round(bar.high, 4),
            "low": round(bar.low, 4),
            "close": round(bar.close, 4),
            "volume": bar.volume,
        }
        for bar in price_history.bars
    ]

    # Convert to pandas for technical indicator computation
    closes = pd.Series([bar.close for bar in price_history.bars], dtype=float)
    dates = pd.Series([bar.date for bar in price_history.bars])

    # Compute moving averages
    moving_averages = _compute_moving_averages(closes, dates)

    # Compute RSI(14)
    rsi_14 = _compute_rsi(closes, dates, period=14)

    # Get sector performance
    sector_performance = _get_sector_performance(fundamentals)

    # Build response
    response_body = {
        "ticker": ticker,
        "price_history": price_history_data,
        "moving_averages": moving_averages,
        "rsi_14": rsi_14,
        "sector_performance": sector_performance,
    }

    return success_response(response_body)
