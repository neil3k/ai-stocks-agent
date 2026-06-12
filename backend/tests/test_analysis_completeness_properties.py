"""Property-based tests for analysis result completeness.

**Validates: Requirements 2.8**

Property 3: Analysis result completeness
- For any valid market data input, the AnalysisResult SHALL always contain the ticker
  symbol, each available sub-score with its label, the overall ConvictionScore, a list
  of skipped assessments (which may be empty), and a timestamp of when the analysis was
  performed. Any assessment not listed in skipped_assessments must have a non-None sub-score.

Properties verified:
1. result.ticker always equals the input ticker
2. result.conviction_score is always in [1, 100]
3. result.timestamp is always non-None
4. result.skipped_assessments is always a list (may be empty)
5. For each assessment NOT in skipped_assessments, the corresponding score field is non-None
6. For each assessment IN skipped_assessments, the corresponding score field is None
7. The union of scored assessments + skipped assessments = {"quality", "valuation", "trend", "risk", "upside"}
"""

from datetime import date, datetime, timezone
from typing import Optional

import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from src.models.analysis import AnalysisResult
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.services.analysis import DefaultAnalysisEngine


# --- Hypothesis Strategies ---

ALL_ASSESSMENTS = {"quality", "valuation", "trend", "risk", "upside"}

# Ticker symbols: non-empty alphanumeric strings with optional dots (e.g. "VWRL.L")
ticker_st = st.from_regex(r"[A-Z][A-Z0-9]{0,5}(\.[A-Z])?", fullmatch=True)

# Positive floats for prices (must be > 0 for valid OHLCV)
positive_float_st = st.floats(min_value=0.01, max_value=10000.0, allow_nan=False, allow_infinity=False)

# Volume: positive integers
volume_st = st.integers(min_value=1, max_value=100_000_000)

# Strategy for a single OHLCV bar with valid prices
@st.composite
def ohlcv_bar_st(draw):
    """Generate a valid OHLCVBar with consistent OHLC relationships."""
    close = draw(positive_float_st)
    # Generate open, high, low relative to close
    open_price = draw(st.floats(min_value=close * 0.8, max_value=close * 1.2, allow_nan=False, allow_infinity=False))
    high = max(close, open_price) * draw(st.floats(min_value=1.0, max_value=1.05, allow_nan=False, allow_infinity=False))
    low = min(close, open_price) * draw(st.floats(min_value=0.95, max_value=1.0, allow_nan=False, allow_infinity=False))
    volume = draw(volume_st)
    return OHLCVBar(
        date=date(2020, 1, 1),
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume=volume,
    )


# Strategy for price history with variable number of bars (0 to 300)
@st.composite
def price_history_st(draw, ticker: str = "AAPL"):
    """Generate a PriceHistory with 0 to 300 bars."""
    num_bars = draw(st.integers(min_value=0, max_value=300))
    bars = draw(st.lists(ohlcv_bar_st(), min_size=num_bars, max_size=num_bars))
    return PriceHistory(
        ticker=ticker,
        bars=bars,
        start_date=date(2020, 1, 1),
        end_date=date(2023, 1, 1),
    )


# Strategy for fundamentals with optional fields
@st.composite
def fundamentals_st(draw, ticker: str = "AAPL"):
    """Generate Fundamentals with randomly present/absent fields."""
    # Each field is independently optional
    pe_ratio = draw(st.one_of(
        st.none(),
        st.floats(min_value=0.1, max_value=200.0, allow_nan=False, allow_infinity=False),
    ))
    ps_ratio = draw(st.one_of(
        st.none(),
        st.floats(min_value=0.1, max_value=100.0, allow_nan=False, allow_infinity=False),
    ))
    dividend_yield = draw(st.one_of(
        st.none(),
        st.floats(min_value=0.0, max_value=0.2, allow_nan=False, allow_infinity=False),
    ))
    market_cap = draw(st.one_of(
        st.none(),
        st.floats(min_value=1e6, max_value=3e12, allow_nan=False, allow_infinity=False),
    ))
    revenue_growth_3y = draw(st.one_of(
        st.none(),
        st.floats(min_value=-0.5, max_value=1.0, allow_nan=False, allow_infinity=False),
    ))
    net_profit_margin = draw(st.one_of(
        st.none(),
        st.floats(min_value=-0.5, max_value=1.0, allow_nan=False, allow_infinity=False),
    ))
    return_on_equity = draw(st.one_of(
        st.none(),
        st.floats(min_value=-0.5, max_value=1.0, allow_nan=False, allow_infinity=False),
    ))
    pe_5y_avg = draw(st.one_of(
        st.none(),
        st.floats(min_value=0.1, max_value=200.0, allow_nan=False, allow_infinity=False),
    ))
    ps_5y_avg = draw(st.one_of(
        st.none(),
        st.floats(min_value=0.1, max_value=100.0, allow_nan=False, allow_infinity=False),
    ))

    return Fundamentals(
        ticker=ticker,
        pe_ratio=pe_ratio,
        ps_ratio=ps_ratio,
        dividend_yield=dividend_yield,
        market_cap=market_cap,
        market_cap_currency="USD",
        revenue_growth_3y=revenue_growth_3y,
        net_profit_margin=net_profit_margin,
        return_on_equity=return_on_equity,
        pe_5y_avg=pe_5y_avg,
        ps_5y_avg=ps_5y_avg,
        sector="Technology",
    )


# --- Helper to get score field from assessment name ---

def _get_score_for_assessment(result: AnalysisResult, assessment: str) -> Optional[int]:
    """Get the score field value for a given assessment name."""
    mapping = {
        "quality": result.sub_scores.quality,
        "valuation": result.sub_scores.valuation,
        "trend": result.sub_scores.trend,
        "risk": result.sub_scores.risk,
        "upside": result.sub_scores.upside,
    }
    return mapping[assessment]


# --- Property Tests ---


class TestAnalysisResultCompleteness:
    """Property 3: Analysis result completeness.

    **Validates: Requirements 2.8**
    """

    def setup_method(self):
        self.engine = DefaultAnalysisEngine()

    @given(
        ticker=ticker_st,
        data=st.data(),
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_ticker_always_equals_input(self, ticker, data):
        """result.ticker always equals the input ticker.

        **Validates: Requirements 2.8**
        """
        price_history = data.draw(price_history_st(ticker=ticker))
        fundamentals = data.draw(fundamentals_st(ticker=ticker))

        result = self.engine.analyse(ticker, price_history, fundamentals)

        assert result.ticker == ticker

    @given(
        ticker=ticker_st,
        data=st.data(),
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_conviction_score_always_bounded(self, ticker, data):
        """result.conviction_score is always in [1, 100].

        **Validates: Requirements 2.8**
        """
        price_history = data.draw(price_history_st(ticker=ticker))
        fundamentals = data.draw(fundamentals_st(ticker=ticker))

        result = self.engine.analyse(ticker, price_history, fundamentals)

        assert 1 <= result.conviction_score <= 100

    @given(
        ticker=ticker_st,
        data=st.data(),
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_timestamp_always_present(self, ticker, data):
        """result.timestamp is always non-None.

        **Validates: Requirements 2.8**
        """
        price_history = data.draw(price_history_st(ticker=ticker))
        fundamentals = data.draw(fundamentals_st(ticker=ticker))

        result = self.engine.analyse(ticker, price_history, fundamentals)

        assert result.timestamp is not None
        assert isinstance(result.timestamp, datetime)

    @given(
        ticker=ticker_st,
        data=st.data(),
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_skipped_assessments_always_a_list(self, ticker, data):
        """result.skipped_assessments is always a list (may be empty).

        **Validates: Requirements 2.8**
        """
        price_history = data.draw(price_history_st(ticker=ticker))
        fundamentals = data.draw(fundamentals_st(ticker=ticker))

        result = self.engine.analyse(ticker, price_history, fundamentals)

        assert isinstance(result.skipped_assessments, list)

    @given(
        ticker=ticker_st,
        data=st.data(),
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_non_skipped_assessments_have_scores(self, ticker, data):
        """For each assessment NOT in skipped_assessments, the corresponding score is non-None.

        **Validates: Requirements 2.8**
        """
        price_history = data.draw(price_history_st(ticker=ticker))
        fundamentals = data.draw(fundamentals_st(ticker=ticker))

        result = self.engine.analyse(ticker, price_history, fundamentals)

        scored_assessments = ALL_ASSESSMENTS - set(result.skipped_assessments)
        for assessment in scored_assessments:
            score = _get_score_for_assessment(result, assessment)
            assert score is not None, (
                f"Assessment '{assessment}' is not in skipped_assessments but has None score"
            )

    @given(
        ticker=ticker_st,
        data=st.data(),
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_skipped_assessments_have_none_scores(self, ticker, data):
        """For each assessment IN skipped_assessments, the corresponding score is None.

        **Validates: Requirements 2.8**
        """
        price_history = data.draw(price_history_st(ticker=ticker))
        fundamentals = data.draw(fundamentals_st(ticker=ticker))

        result = self.engine.analyse(ticker, price_history, fundamentals)

        for assessment in result.skipped_assessments:
            score = _get_score_for_assessment(result, assessment)
            assert score is None, (
                f"Assessment '{assessment}' is in skipped_assessments but has non-None score: {score}"
            )

    @given(
        ticker=ticker_st,
        data=st.data(),
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_scored_plus_skipped_equals_all_assessments(self, ticker, data):
        """The union of scored assessments + skipped assessments = all 5 assessments.

        **Validates: Requirements 2.8**
        """
        price_history = data.draw(price_history_st(ticker=ticker))
        fundamentals = data.draw(fundamentals_st(ticker=ticker))

        result = self.engine.analyse(ticker, price_history, fundamentals)

        # Determine which assessments have scores
        scored = set()
        for assessment in ALL_ASSESSMENTS:
            if _get_score_for_assessment(result, assessment) is not None:
                scored.add(assessment)

        skipped = set(result.skipped_assessments)

        # The union must equal all assessments
        assert scored | skipped == ALL_ASSESSMENTS, (
            f"scored={scored}, skipped={skipped}, "
            f"missing={ALL_ASSESSMENTS - (scored | skipped)}, "
            f"overlap={scored & skipped}"
        )

        # No overlap between scored and skipped
        assert scored & skipped == set(), (
            f"Assessments appear in both scored and skipped: {scored & skipped}"
        )
