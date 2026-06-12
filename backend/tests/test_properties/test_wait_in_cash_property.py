"""Property-based tests for low conviction WAIT_IN_CASH behavior.

# Feature: ai-stock-trading-agent, Property 6: Low conviction produces WAIT_IN_CASH

**Validates: Requirements 4.2**

Property 6: Low conviction produces WAIT_IN_CASH
- For ANY conviction score in [1, 59], the generated recommendation SHALL have
  action=WAIT and suggested_allocation_gbp=£0.00.
- For a conviction score of exactly 60, the generated recommendation SHALL NOT
  have action=WAIT (boundary test confirming threshold behavior).
"""

from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from src.models.analysis import AnalysisResult, SubScores
from src.models.portfolio import Portfolio
from src.models.recommendation import Action, Recommendation
from src.services.recommendation_generator import DefaultRecommendationGenerator


# --- Hypothesis Strategies ---

# Strategy for ticker symbols
ticker_st = st.sampled_from([
    "AAPL", "MSFT", "GOOGL", "AMZN", "VWRL.L", "HSBA.L", "TSLA", "META",
])

# Strategy for optional sub-scores (1-100 or None)
optional_score_st = st.one_of(st.none(), st.integers(min_value=1, max_value=100))

# Strategy for optional upside estimate
optional_upside_st = st.one_of(
    st.none(),
    st.floats(min_value=-50.0, max_value=500.0, allow_nan=False, allow_infinity=False),
)

# Strategy for skipped assessments
skipped_assessments_st = st.lists(
    st.sampled_from(["quality", "valuation", "trend", "risk", "upside"]),
    min_size=0,
    max_size=3,
    unique=True,
)


@st.composite
def low_conviction_analysis_st(draw):
    """Generate AnalysisResult with conviction score strictly below 60 (range [1, 59])."""
    ticker = draw(ticker_st)
    conviction_score = draw(st.integers(min_value=1, max_value=59))
    quality_score = draw(optional_score_st)
    valuation_score = draw(optional_score_st)
    trend_score = draw(optional_score_st)
    risk_score = draw(optional_score_st)
    upside_estimate = draw(optional_upside_st)
    skipped = draw(skipped_assessments_st)

    sub_scores = SubScores(
        quality=quality_score,
        valuation=valuation_score,
        trend=trend_score,
        risk=risk_score,
        upside=None,
    )

    return AnalysisResult(
        ticker=ticker,
        quality_score=quality_score,
        valuation_score=valuation_score,
        trend_score=trend_score,
        risk_score=risk_score,
        upside_estimate=upside_estimate,
        sub_scores=sub_scores,
        conviction_score=conviction_score,
        skipped_assessments=skipped,
    )


@st.composite
def boundary_conviction_analysis_st(draw):
    """Generate AnalysisResult with conviction score exactly 60 (the threshold)."""
    ticker = draw(ticker_st)
    quality_score = draw(optional_score_st)
    valuation_score = draw(optional_score_st)
    trend_score = draw(optional_score_st)
    risk_score = draw(optional_score_st)
    upside_estimate = draw(optional_upside_st)
    skipped = draw(skipped_assessments_st)

    sub_scores = SubScores(
        quality=quality_score,
        valuation=valuation_score,
        trend=trend_score,
        risk=risk_score,
        upside=None,
    )

    return AnalysisResult(
        ticker=ticker,
        quality_score=quality_score,
        valuation_score=valuation_score,
        trend_score=trend_score,
        risk_score=risk_score,
        upside_estimate=upside_estimate,
        sub_scores=sub_scores,
        conviction_score=60,
        skipped_assessments=skipped,
    )


# Strategy for portfolio with available cash
portfolio_st = st.builds(
    Portfolio,
    user_id=st.just("test_user"),
    positions=st.just([]),
    available_cash=st.floats(min_value=1.0, max_value=10000.0, allow_nan=False, allow_infinity=False),
    total_value=st.floats(min_value=1.0, max_value=10000.0, allow_nan=False, allow_infinity=False),
)


def _create_generator() -> DefaultRecommendationGenerator:
    """Create a DefaultRecommendationGenerator with mocked dependencies."""
    mock_market_data = MagicMock()
    mock_analysis_engine = MagicMock()
    mock_risk_engine = MagicMock()
    mock_openai_client = MagicMock()

    return DefaultRecommendationGenerator(
        market_data_service=mock_market_data,
        analysis_engine=mock_analysis_engine,
        risk_engine=mock_risk_engine,
        openai_client=mock_openai_client,
        min_conviction=60,
        user_id="test_user",
    )


# --- Property Tests ---


class TestLowConvictionWaitInCash:
    """Property 6: Low conviction produces WAIT_IN_CASH.

    **Validates: Requirements 4.2**
    """

    @given(analysis=low_conviction_analysis_st(), portfolio=portfolio_st)
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_low_conviction_produces_wait_action(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY conviction score in [1, 59], the generated recommendation SHALL
        have action=WAIT.

        **Validates: Requirements 4.2**
        """
        generator = _create_generator()
        recommendation = generator.generate(
            ticker=analysis.ticker, analysis=analysis, portfolio=portfolio
        )

        assert isinstance(recommendation, Recommendation)
        assert recommendation.action == Action.WAIT, (
            f"Expected action=WAIT for conviction_score={analysis.conviction_score}, "
            f"but got action={recommendation.action}"
        )

    @given(analysis=low_conviction_analysis_st(), portfolio=portfolio_st)
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_low_conviction_produces_zero_allocation(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY conviction score in [1, 59], the generated recommendation SHALL
        have suggested_allocation_gbp=£0.00.

        **Validates: Requirements 4.2**
        """
        generator = _create_generator()
        recommendation = generator.generate(
            ticker=analysis.ticker, analysis=analysis, portfolio=portfolio
        )

        assert isinstance(recommendation, Recommendation)
        assert recommendation.suggested_allocation_gbp == 0.00, (
            f"Expected allocation=£0.00 for conviction_score={analysis.conviction_score}, "
            f"but got allocation=£{recommendation.suggested_allocation_gbp}"
        )

    @given(analysis=low_conviction_analysis_st(), portfolio=portfolio_st)
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_low_conviction_produces_zero_quantity(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY conviction score in [1, 59], the generated recommendation SHALL
        have quantity=0.0 (no shares to purchase).

        **Validates: Requirements 4.2**
        """
        generator = _create_generator()
        recommendation = generator.generate(
            ticker=analysis.ticker, analysis=analysis, portfolio=portfolio
        )

        assert isinstance(recommendation, Recommendation)
        assert recommendation.quantity == 0.0, (
            f"Expected quantity=0.0 for conviction_score={analysis.conviction_score}, "
            f"but got quantity={recommendation.quantity}"
        )

    @given(analysis=boundary_conviction_analysis_st(), portfolio=portfolio_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_boundary_conviction_60_does_not_produce_wait(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For a conviction score of exactly 60 (the threshold), the generated
        recommendation SHALL NOT have action=WAIT, confirming the boundary behavior
        where conviction >= 60 proceeds to a non-WAIT action.

        **Validates: Requirements 4.2**
        """
        # For conviction=60, the generator should NOT take the WAIT path.
        # It will proceed to fetch price, calculate allocation, and run risk checks.
        # We need to mock the market data service and risk engine to allow it through.
        mock_market_data = MagicMock()
        mock_analysis_engine = MagicMock()
        mock_risk_engine = MagicMock()
        mock_openai_client = MagicMock()

        # Mock price fetching
        mock_price_history = MagicMock()
        mock_price_history.bars = [MagicMock(close=100.0)]
        mock_market_data.fetch_price_history.return_value = mock_price_history

        # Mock risk engine to approve
        from src.models.risk import RiskResult
        mock_risk_engine.validate.return_value = RiskResult(
            approved=True,
            violations=[],
            ticker=analysis.ticker,
            recommendation_value_gbp=1.0,
            portfolio_value_gbp=portfolio.total_value,
        )

        # Mock OpenAI thesis generation
        from src.services.openai_client import ThesisResult
        mock_openai_client.generate_thesis.return_value = ThesisResult(
            thesis="Test thesis for boundary conviction score.",
            risks=["Risk 1: Market volatility", "Risk 2: Sector rotation"],
            ai_generated=False,
            quantitative_data={"ticker": analysis.ticker, "conviction_score": 60},
        )

        # Mock fundamentals fetch
        from src.models.market_data import Fundamentals
        mock_market_data.fetch_fundamentals.return_value = Fundamentals(
            ticker=analysis.ticker,
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data,
            analysis_engine=mock_analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        recommendation = generator.generate(
            ticker=analysis.ticker, analysis=analysis, portfolio=portfolio
        )

        assert isinstance(recommendation, Recommendation)
        assert recommendation.action != Action.WAIT, (
            f"Expected action != WAIT for conviction_score=60 (at threshold), "
            f"but got action={recommendation.action}. Conviction at threshold "
            f"should proceed to BUY/HOLD/SELL, not WAIT."
        )
