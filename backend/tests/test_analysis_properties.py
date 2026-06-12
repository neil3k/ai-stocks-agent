"""Property-based tests for the AnalysisEngine sub-score bounds.

# Feature: ai-stock-trading-agent, Property 1: Analysis sub-scores are bounded

Uses Hypothesis to verify that the DefaultAnalysisEngine produces sub-scores
within [1, 100] for any valid market data input.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5**
"""

from datetime import date, datetime, timezone
from typing import Optional

from hypothesis import given, settings, assume
from hypothesis import strategies as st

from src.models.analysis import AnalysisResult
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.services.analysis import DefaultAnalysisEngine


# --- Hypothesis Strategies ---

# Generate optional float fields for Fundamentals (None or a reasonable range)
optional_ratio = st.one_of(
    st.none(),
    st.floats(min_value=-5.0, max_value=200.0, allow_nan=False, allow_infinity=False),
)

optional_positive_ratio = st.one_of(
    st.none(),
    st.floats(min_value=0.0, max_value=200.0, allow_nan=False, allow_infinity=False),
)

optional_pct = st.one_of(
    st.none(),
    st.floats(min_value=-1.0, max_value=2.0, allow_nan=False, allow_infinity=False),
)

# Strategy for Fundamentals with optional fields
fundamentals_strategy = st.builds(
    Fundamentals,
    ticker=st.just("TEST"),
    pe_ratio=optional_ratio,
    ps_ratio=optional_ratio,
    dividend_yield=optional_pct,
    market_cap=st.one_of(st.none(), st.floats(min_value=0, max_value=1e15, allow_nan=False, allow_infinity=False)),
    market_cap_currency=st.one_of(st.none(), st.sampled_from(["USD", "GBP"])),
    revenue_growth_3y=optional_pct,
    net_profit_margin=optional_pct,
    return_on_equity=optional_pct,
    pe_5y_avg=optional_positive_ratio,
    ps_5y_avg=optional_positive_ratio,
    sector=st.one_of(st.none(), st.sampled_from(["Technology", "Healthcare", "Finance", "Energy"])),
)

# Strategy for close prices (must be positive for meaningful price data)
close_price_strategy = st.floats(min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False)


@st.composite
def price_history_strategy(draw):
    """Generate random PriceHistory with 0 to 500 bars and varying close prices."""
    num_bars = draw(st.integers(min_value=0, max_value=500))
    bars = []
    for _ in range(num_bars):
        close = draw(close_price_strategy)
        # Generate OHLCV bar with close as the anchor
        high = close * draw(st.floats(min_value=1.0, max_value=1.1, allow_nan=False, allow_infinity=False))
        low = close * draw(st.floats(min_value=0.9, max_value=1.0, allow_nan=False, allow_infinity=False))
        open_price = draw(st.floats(min_value=low, max_value=high, allow_nan=False, allow_infinity=False))
        volume = draw(st.integers(min_value=0, max_value=100_000_000))
        bars.append(
            OHLCVBar(
                date=date(2020, 1, 1),
                open=open_price,
                high=high,
                low=low,
                close=close,
                volume=volume,
            )
        )
    start_date = date(2020, 1, 1)
    end_date = date(2023, 1, 1)
    return PriceHistory(
        ticker="TEST",
        bars=bars,
        start_date=start_date,
        end_date=end_date,
    )


# --- Engine Instance ---

engine = DefaultAnalysisEngine()


# --- Property Tests ---


class TestAnalysisSubScoreBounds:
    """Property 1: Analysis sub-scores are bounded.

    For any valid market data input (price history, fundamentals), each analysis
    sub-score (quality, valuation, trend, risk, upside) produced by the
    AnalysisEngine SHALL be an integer between 1 and 100 inclusive.

    **Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5**
    """

    @given(
        fundamentals=fundamentals_strategy,
        price_history=price_history_strategy(),
    )
    @settings(max_examples=200)
    def test_all_sub_scores_bounded_1_to_100(
        self, fundamentals: Fundamentals, price_history: PriceHistory
    ):
        """All non-None sub-scores produced by analyse() must be integers in [1, 100]."""
        result = engine.analyse("TEST", price_history, fundamentals)

        # Check quality sub-score
        if result.sub_scores.quality is not None:
            assert isinstance(result.sub_scores.quality, int), (
                f"quality sub-score should be int, got {type(result.sub_scores.quality)}"
            )
            assert 1 <= result.sub_scores.quality <= 100, (
                f"quality sub-score {result.sub_scores.quality} not in [1, 100]"
            )

        # Check valuation sub-score
        if result.sub_scores.valuation is not None:
            assert isinstance(result.sub_scores.valuation, int), (
                f"valuation sub-score should be int, got {type(result.sub_scores.valuation)}"
            )
            assert 1 <= result.sub_scores.valuation <= 100, (
                f"valuation sub-score {result.sub_scores.valuation} not in [1, 100]"
            )

        # Check trend sub-score
        if result.sub_scores.trend is not None:
            assert isinstance(result.sub_scores.trend, int), (
                f"trend sub-score should be int, got {type(result.sub_scores.trend)}"
            )
            assert 1 <= result.sub_scores.trend <= 100, (
                f"trend sub-score {result.sub_scores.trend} not in [1, 100]"
            )

        # Check risk sub-score
        if result.sub_scores.risk is not None:
            assert isinstance(result.sub_scores.risk, int), (
                f"risk sub-score should be int, got {type(result.sub_scores.risk)}"
            )
            assert 1 <= result.sub_scores.risk <= 100, (
                f"risk sub-score {result.sub_scores.risk} not in [1, 100]"
            )

        # Check upside sub-score
        if result.sub_scores.upside is not None:
            assert isinstance(result.sub_scores.upside, int), (
                f"upside sub-score should be int, got {type(result.sub_scores.upside)}"
            )
            assert 1 <= result.sub_scores.upside <= 100, (
                f"upside sub-score {result.sub_scores.upside} not in [1, 100]"
            )

    @given(
        fundamentals=fundamentals_strategy,
        price_history=price_history_strategy(),
    )
    @settings(max_examples=200)
    def test_top_level_scores_match_sub_scores(
        self, fundamentals: Fundamentals, price_history: PriceHistory
    ):
        """Top-level score fields must match sub_scores fields and be bounded."""
        result = engine.analyse("TEST", price_history, fundamentals)

        # quality_score matches sub_scores.quality
        assert result.quality_score == result.sub_scores.quality
        if result.quality_score is not None:
            assert 1 <= result.quality_score <= 100

        # valuation_score matches sub_scores.valuation
        assert result.valuation_score == result.sub_scores.valuation
        if result.valuation_score is not None:
            assert 1 <= result.valuation_score <= 100

        # trend_score matches sub_scores.trend
        assert result.trend_score == result.sub_scores.trend
        if result.trend_score is not None:
            assert 1 <= result.trend_score <= 100

        # risk_score matches sub_scores.risk
        assert result.risk_score == result.sub_scores.risk
        if result.risk_score is not None:
            assert 1 <= result.risk_score <= 100
