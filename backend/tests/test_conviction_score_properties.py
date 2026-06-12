"""Property-based tests for Conviction Score bounds.

**Validates: Requirements 2.6, 2.7**

Property 2: Conviction Score is a bounded weighted combination
- For any set of valid sub-scores (each between 1 and 100), the ConvictionScore
  produced as their weighted combination SHALL be an integer between 1 and 100
  inclusive, and when sub-scores are excluded due to missing data, the remaining
  sub-scores SHALL still produce a valid ConvictionScore in [1, 100].
"""

from datetime import date
from typing import Optional

import pytest
from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st

from src.models.analysis import AnalysisResult
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.services.analysis import DefaultAnalysisEngine


# --- Hypothesis Strategies ---

# Valid sub-score: integer in [1, 100]
valid_sub_score_st = st.integers(min_value=1, max_value=100)

# All five sub-score keys
ALL_SCORE_KEYS = ["quality", "valuation", "trend", "risk", "upside"]

# Strategy for a full sub-score dict (all 5 keys present, each in [1, 100])
full_sub_scores_st = st.fixed_dictionaries({
    "quality": valid_sub_score_st,
    "valuation": valid_sub_score_st,
    "trend": valid_sub_score_st,
    "risk": valid_sub_score_st,
    "upside": valid_sub_score_st,
})

# Strategy for a partial sub-score dict (some keys missing)
# Uses st.lists to pick a random non-empty subset of keys, then maps to a dict
partial_sub_scores_st = st.lists(
    st.sampled_from(ALL_SCORE_KEYS),
    min_size=1,
    max_size=4,
    unique=True,
).flatmap(
    lambda keys: st.fixed_dictionaries({k: valid_sub_score_st for k in keys})
)

# Strategy for any valid sub-score dict (full or partial, including single-key and empty)
any_sub_scores_st = st.one_of(
    full_sub_scores_st,
    partial_sub_scores_st,
    st.just({}),  # empty dict (all scores missing)
)


# --- Strategies for end-to-end test via analyse() ---

# Generate fundamentals with random optional fields
def _fundamentals_strategy():
    """Generate Fundamentals with random optional fields to exercise various code paths."""
    return st.builds(
        Fundamentals,
        ticker=st.just("TEST"),
        pe_ratio=st.one_of(st.none(), st.floats(min_value=0.1, max_value=100.0, allow_nan=False, allow_infinity=False)),
        ps_ratio=st.one_of(st.none(), st.floats(min_value=0.1, max_value=50.0, allow_nan=False, allow_infinity=False)),
        dividend_yield=st.one_of(st.none(), st.floats(min_value=0.0, max_value=0.15, allow_nan=False, allow_infinity=False)),
        market_cap=st.one_of(st.none(), st.floats(min_value=1e6, max_value=1e12, allow_nan=False, allow_infinity=False)),
        market_cap_currency=st.one_of(st.none(), st.sampled_from(["USD", "GBP"])),
        revenue_growth_3y=st.one_of(st.none(), st.floats(min_value=-0.5, max_value=1.0, allow_nan=False, allow_infinity=False)),
        net_profit_margin=st.one_of(st.none(), st.floats(min_value=-0.3, max_value=0.5, allow_nan=False, allow_infinity=False)),
        return_on_equity=st.one_of(st.none(), st.floats(min_value=-0.3, max_value=0.6, allow_nan=False, allow_infinity=False)),
        pe_5y_avg=st.one_of(st.none(), st.floats(min_value=1.0, max_value=80.0, allow_nan=False, allow_infinity=False)),
        ps_5y_avg=st.one_of(st.none(), st.floats(min_value=0.5, max_value=30.0, allow_nan=False, allow_infinity=False)),
        sector=st.one_of(st.none(), st.sampled_from(["Technology", "Healthcare", "Finance", "Energy"])),
    )


def _price_history_strategy():
    """Generate PriceHistory with varying bar counts and prices."""
    return st.integers(min_value=0, max_value=300).flatmap(
        lambda num_bars: st.builds(
            _build_price_history,
            num_bars=st.just(num_bars),
            start_price=st.floats(min_value=1.0, max_value=1000.0, allow_nan=False, allow_infinity=False),
            daily_return=st.floats(min_value=-0.03, max_value=0.03, allow_nan=False, allow_infinity=False),
        )
    )


def _build_price_history(num_bars: int, start_price: float, daily_return: float) -> PriceHistory:
    """Build a synthetic PriceHistory from parameters."""
    bars = []
    price = start_price
    for _ in range(num_bars):
        price = max(0.01, price * (1 + daily_return))
        bars.append(
            OHLCVBar(
                date=date(2020, 1, 1),
                open=price * 0.99,
                high=price * 1.02,
                low=price * 0.98,
                close=price,
                volume=100000,
            )
        )
    return PriceHistory(
        ticker="TEST",
        bars=bars,
        start_date=date(2020, 1, 1),
        end_date=date(2023, 1, 1),
    )


# --- Property Tests ---


class TestConvictionScoreBoundsProperty:
    """Property 2: Conviction Score is a bounded weighted combination.

    **Validates: Requirements 2.6, 2.7**
    """

    def setup_method(self):
        self.engine = DefaultAnalysisEngine()

    @given(scores=full_sub_scores_st)
    @settings(max_examples=100)
    def test_full_scores_produce_bounded_conviction(self, scores):
        """For any full set of valid sub-scores (each in [1, 100]), the ConvictionScore
        SHALL be an integer in [1, 100].

        **Validates: Requirements 2.6**
        """
        conviction = self.engine._compute_conviction(scores)

        assert isinstance(conviction, int), f"ConvictionScore must be int, got {type(conviction)}"
        assert 1 <= conviction <= 100, (
            f"ConvictionScore {conviction} out of bounds [1, 100] for scores {scores}"
        )

    @given(scores=partial_sub_scores_st)
    @settings(max_examples=100)
    def test_partial_scores_produce_bounded_conviction(self, scores):
        """When sub-scores are excluded due to missing data, the remaining sub-scores
        SHALL still produce a valid ConvictionScore in [1, 100].

        **Validates: Requirements 2.7**
        """
        conviction = self.engine._compute_conviction(scores)

        assert isinstance(conviction, int), f"ConvictionScore must be int, got {type(conviction)}"
        assert 1 <= conviction <= 100, (
            f"ConvictionScore {conviction} out of bounds [1, 100] for partial scores {scores}"
        )

    @given(scores=any_sub_scores_st)
    @settings(max_examples=100)
    def test_any_valid_scores_produce_bounded_conviction(self, scores):
        """For any combination of valid sub-scores (including empty), the ConvictionScore
        SHALL be an integer in [1, 100].

        **Validates: Requirements 2.6, 2.7**
        """
        conviction = self.engine._compute_conviction(scores)

        assert isinstance(conviction, int), f"ConvictionScore must be int, got {type(conviction)}"
        assert 1 <= conviction <= 100, (
            f"ConvictionScore {conviction} out of bounds [1, 100] for scores {scores}"
        )

    @given(
        fundamentals=_fundamentals_strategy(),
        price_history=_price_history_strategy(),
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_end_to_end_analyse_produces_bounded_conviction(self, fundamentals, price_history):
        """End-to-end: for any generated market data, the ConvictionScore produced by
        analyse() SHALL be an integer in [1, 100].

        **Validates: Requirements 2.6, 2.7**
        """
        result = self.engine.analyse("TEST", price_history, fundamentals)

        assert isinstance(result, AnalysisResult)
        assert isinstance(result.conviction_score, int), (
            f"ConvictionScore must be int, got {type(result.conviction_score)}"
        )
        assert 1 <= result.conviction_score <= 100, (
            f"ConvictionScore {result.conviction_score} out of bounds [1, 100]"
        )
