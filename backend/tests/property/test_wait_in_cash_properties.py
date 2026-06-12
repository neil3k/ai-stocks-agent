# Feature: ai-stock-trading-agent, Property 6: Low conviction produces WAIT_IN_CASH
"""Property-based tests for low conviction WAIT_IN_CASH behavior.

**Validates: Requirements 4.2**

Property 6: Low conviction produces WAIT_IN_CASH
- For ANY set of analysed opportunities where all ConvictionScores are below 60,
  the Agent SHALL produce a recommendation with action "WAIT" and suggested
  allocation of £0.00.
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from hypothesis import given, settings
from hypothesis import strategies as st

from src.models.analysis import AnalysisResult, SubScores
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.models.portfolio import Portfolio, Position
from src.models.recommendation import Action
from src.models.risk import RiskResult
from src.services.openai_client import OpenAIClient
from src.services.recommendation_generator import DefaultRecommendationGenerator


# --- Hypothesis Strategies ---

# Strategy for ticker symbols (1-5 uppercase letters, optionally with .L suffix for UK)
ticker_st = st.from_regex(r"[A-Z]{1,5}(\.[A-Z])?", fullmatch=True)

# Strategy for conviction scores strictly below 60 (valid range 1-59)
low_conviction_st = st.integers(min_value=1, max_value=59)

# Strategy for sub-scores (1-100 or None)
optional_score_st = st.one_of(st.none(), st.integers(min_value=1, max_value=100))

# Strategy for upside estimate
optional_upside_st = st.one_of(
    st.none(),
    st.floats(min_value=-50.0, max_value=200.0, allow_nan=False, allow_infinity=False),
)

# Strategy for available cash (positive GBP amount)
cash_st = st.floats(min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False)


@st.composite
def low_conviction_analysis_st(draw):
    """Generate an AnalysisResult with conviction_score strictly below 60."""
    ticker = draw(ticker_st)
    conviction = draw(low_conviction_st)
    quality = draw(optional_score_st)
    valuation = draw(optional_score_st)
    trend = draw(optional_score_st)
    risk = draw(optional_score_st)
    upside = draw(optional_upside_st)

    return AnalysisResult(
        ticker=ticker,
        quality_score=quality,
        valuation_score=valuation,
        trend_score=trend,
        risk_score=risk,
        upside_estimate=upside,
        sub_scores=SubScores(
            quality=quality,
            valuation=valuation,
            trend=trend,
            risk=risk,
        ),
        conviction_score=conviction,
        skipped_assessments=[],
    )


@st.composite
def portfolio_st(draw):
    """Generate a valid Portfolio with some cash."""
    cash = draw(cash_st)
    return Portfolio(
        user_id="test_user",
        positions=[],
        available_cash=cash,
        total_value=cash,
    )


@st.composite
def low_conviction_analyses_list_st(draw):
    """Generate a non-empty list of AnalysisResults all with conviction < 60."""
    analyses = draw(
        st.lists(low_conviction_analysis_st(), min_size=1, max_size=10)
    )
    return analyses


def _make_generator(analyses_by_ticker: dict[str, AnalysisResult]) -> DefaultRecommendationGenerator:
    """Create a DefaultRecommendationGenerator with mocked dependencies.

    The MarketDataService and AnalysisEngine are mocked to return predetermined
    results for each ticker. The RiskEngine and OpenAIClient are also mocked
    but should not be called when all convictions are below threshold.
    """
    market_data_service = MagicMock()
    analysis_engine = MagicMock()
    risk_engine = MagicMock()
    openai_client = MagicMock(spec=OpenAIClient)

    # Set up market data service to return minimal valid data for any ticker
    def fake_fetch_price_history(ticker, years=3):
        return PriceHistory(
            ticker=ticker,
            bars=[
                OHLCVBar(
                    date=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    open=100.0,
                    high=101.0,
                    low=99.0,
                    close=100.5,
                    volume=1000,
                )
            ],
        )

    def fake_fetch_fundamentals(ticker):
        return Fundamentals(ticker=ticker)

    market_data_service.fetch_price_history.side_effect = fake_fetch_price_history
    market_data_service.fetch_fundamentals.side_effect = fake_fetch_fundamentals

    # Set up analysis engine to return the predetermined analysis for each ticker
    def fake_analyse(ticker, price_history, fundamentals):
        return analyses_by_ticker[ticker]

    analysis_engine.analyse.side_effect = fake_analyse

    # Risk engine should approve (but shouldn't be called for low conviction)
    risk_engine.validate.return_value = RiskResult(
        approved=True,
        violations=[],
        ticker="UNUSED",
        recommendation_value_gbp=0.0,
        portfolio_value_gbp=0.0,
    )

    generator = DefaultRecommendationGenerator(
        market_data_service=market_data_service,
        analysis_engine=analysis_engine,
        risk_engine=risk_engine,
        openai_client=openai_client,
        min_conviction=60,
        user_id="test_user",
    )

    return generator


# --- Property Tests ---


class TestLowConvictionWaitInCashProperties:
    """Property 6: Low conviction produces WAIT_IN_CASH.

    **Validates: Requirements 4.2**
    """

    @given(
        analysis=low_conviction_analysis_st(),
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_single_ticker_low_conviction_produces_wait(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY single ticker with ConvictionScore < 60, generate() SHALL produce
        a recommendation with action WAIT and suggested_allocation_gbp of £0.00.

        **Validates: Requirements 4.2**
        """
        analyses_by_ticker = {analysis.ticker: analysis}
        generator = _make_generator(analyses_by_ticker)

        recommendation = generator.generate(analysis.ticker, analysis, portfolio)

        assert recommendation.action == Action.WAIT, (
            f"Expected action=WAIT for conviction_score={analysis.conviction_score}, "
            f"got action={recommendation.action}"
        )
        assert recommendation.suggested_allocation_gbp == 0.00, (
            f"Expected allocation=£0.00 for conviction_score={analysis.conviction_score}, "
            f"got allocation=£{recommendation.suggested_allocation_gbp}"
        )

    @given(
        analyses=low_conviction_analyses_list_st(),
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_batch_all_low_conviction_produces_wait_in_cash(
        self,
        analyses: list[AnalysisResult],
        portfolio: Portfolio,
    ):
        """For ANY set of tickers where ALL ConvictionScores are below 60,
        generate_recommendations() SHALL produce a single WAIT_IN_CASH recommendation
        with suggested_allocation_gbp of £0.00.

        **Validates: Requirements 4.2**
        """
        # Ensure unique tickers for the batch (deduplicate by assigning unique tickers)
        unique_analyses = {}
        for i, analysis in enumerate(analyses):
            ticker = f"TST{i}"
            updated = analysis.model_copy(update={"ticker": ticker})
            unique_analyses[ticker] = updated

        watchlist = list(unique_analyses.keys())
        generator = _make_generator(unique_analyses)

        recommendations = generator.generate_recommendations(watchlist, portfolio)

        # Should produce exactly one WAIT_IN_CASH recommendation
        assert len(recommendations) == 1, (
            f"Expected exactly 1 WAIT_IN_CASH recommendation when all scores < 60, "
            f"got {len(recommendations)} recommendations"
        )

        rec = recommendations[0]
        assert rec.action == Action.WAIT, (
            f"Expected action=WAIT for batch with all scores < 60, got action={rec.action}"
        )
        assert rec.suggested_allocation_gbp == 0.00, (
            f"Expected allocation=£0.00 for WAIT_IN_CASH, "
            f"got allocation=£{rec.suggested_allocation_gbp}"
        )

    @given(
        conviction=low_conviction_st,
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_wait_recommendation_has_zero_quantity(
        self,
        conviction: int,
        portfolio: Portfolio,
    ):
        """For ANY low-conviction WAIT recommendation, the quantity SHALL be 0.0.

        **Validates: Requirements 4.2**
        """
        ticker = "TEST"
        analysis = AnalysisResult(
            ticker=ticker,
            sub_scores=SubScores(),
            conviction_score=conviction,
            skipped_assessments=[],
        )

        analyses_by_ticker = {ticker: analysis}
        generator = _make_generator(analyses_by_ticker)

        recommendation = generator.generate(ticker, analysis, portfolio)

        assert recommendation.action == Action.WAIT, (
            f"Expected action=WAIT for conviction={conviction}, got {recommendation.action}"
        )
        assert recommendation.quantity == 0.0, (
            f"Expected quantity=0.0 for WAIT recommendation, got {recommendation.quantity}"
        )
        assert recommendation.suggested_allocation_gbp == 0.00, (
            f"Expected allocation=£0.00 for WAIT, got £{recommendation.suggested_allocation_gbp}"
        )
