# Feature: ai-stock-trading-agent, Property 5: Recommendation field completeness and constraints
"""Property-based tests for recommendation field completeness and constraints.

**Validates: Requirements 4.1, 4.3, 4.4, 4.5, 13.6**

Property 5: Recommendation field completeness and constraints
- For ANY approved analysis (ConvictionScore >= 60, risk-approved), the generated
  recommendation SHALL contain all required fields with:
  - thesis <= 500 characters
  - at least 2 and at most 5 risks
  - ConvictionScore in [0, 100]
  - suggested allocation between £0.01 and available balance
  - holding period >= 12 months for Buy actions
  - quantity with at most 4 decimal places
  - all required fields are non-empty (ticker, company_name, thesis, risks, action)
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional
from unittest.mock import MagicMock

from hypothesis import given, settings
from hypothesis import strategies as st

from src.models.analysis import AnalysisResult, SubScores
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.models.portfolio import Portfolio, Position
from src.models.recommendation import Action, Recommendation
from src.models.risk import RiskResult
from src.services.openai_client import OpenAIClient, PriceHistorySummary, ThesisResult
from src.services.recommendation_generator import DefaultRecommendationGenerator


# --- Hypothesis Strategies ---

# Strategy for ticker symbols (non-empty)
ticker_st = st.from_regex(r"[A-Z]{1,5}(\.[A-Z])?", fullmatch=True)

# Strategy for conviction score >= 60 (qualifying for recommendation)
conviction_score_st = st.integers(min_value=60, max_value=100)

# Strategy for sub-scores (1-100 or None)
optional_score_st = st.one_of(st.none(), st.integers(min_value=1, max_value=100))

# Strategy for upside estimate
optional_upside_st = st.one_of(
    st.none(),
    st.floats(min_value=0.0, max_value=200.0, allow_nan=False, allow_infinity=False),
)

# Strategy for available cash (minimum viable for allocation)
available_cash_st = st.floats(
    min_value=1.0, max_value=100000.0, allow_nan=False, allow_infinity=False
)

# Strategy for current price (positive, reasonable)
current_price_st = st.floats(
    min_value=0.01, max_value=50000.0, allow_nan=False, allow_infinity=False
)


@st.composite
def analysis_result_st(draw):
    """Generate an AnalysisResult with conviction >= 60 (qualifying)."""
    ticker = draw(ticker_st)
    quality = draw(optional_score_st)
    valuation = draw(optional_score_st)
    trend = draw(optional_score_st)
    risk = draw(optional_score_st)
    upside_est = draw(optional_upside_st)
    conviction = draw(conviction_score_st)

    return AnalysisResult(
        ticker=ticker,
        quality_score=quality,
        valuation_score=valuation,
        trend_score=trend,
        risk_score=risk,
        upside_estimate=upside_est,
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
    """Generate a Portfolio with sufficient cash for allocation."""
    available_cash = draw(available_cash_st)
    # Total value is at least the available cash (may have positions too)
    extra_position_value = draw(
        st.floats(min_value=0.0, max_value=10000.0, allow_nan=False, allow_infinity=False)
    )
    total_value = available_cash + extra_position_value

    return Portfolio(
        user_id="test_user",
        positions=[],
        available_cash=available_cash,
        total_value=total_value,
    )


@st.composite
def price_history_st(draw):
    """Generate a minimal PriceHistory with at least one bar."""
    ticker = draw(ticker_st)
    price = draw(current_price_st)
    volume = draw(st.integers(min_value=100, max_value=10_000_000))

    bar = OHLCVBar(
        date=date(2024, 1, 15),
        open=price * 0.99,
        high=price * 1.01,
        low=price * 0.98,
        close=price,
        volume=volume,
    )

    return PriceHistory(
        ticker=ticker,
        bars=[bar],
        start_date=date(2024, 1, 15),
        end_date=date(2024, 1, 15),
    )


# --- Test Class ---


class TestRecommendationFieldCompletenessProperties:
    """Property 5: Recommendation field completeness and constraints.

    **Validates: Requirements 4.1, 4.3, 4.4, 4.5, 13.6**
    """

    def _create_generator(
        self, price: float, fundamentals_ticker: str
    ) -> DefaultRecommendationGenerator:
        """Create a DefaultRecommendationGenerator with mocked dependencies.

        The mocks are configured such that:
        - MarketDataService returns valid price history and fundamentals
        - RiskEngine always approves (simulating risk-approved scenario)
        - OpenAIClient falls back to template (no API key) for deterministic output
        """
        # Mock MarketDataService
        market_data_service = MagicMock()
        market_data_service.fetch_price_history.return_value = PriceHistory(
            ticker=fundamentals_ticker,
            bars=[
                OHLCVBar(
                    date=date(2024, 1, 15),
                    open=price * 0.99,
                    high=price * 1.01,
                    low=price * 0.98,
                    close=price,
                    volume=100000,
                )
            ],
            start_date=date(2024, 1, 15),
            end_date=date(2024, 1, 15),
        )
        market_data_service.fetch_fundamentals.return_value = Fundamentals(
            ticker=fundamentals_ticker,
            pe_ratio=15.0,
            market_cap=50_000_000_000.0,
            market_cap_currency="USD",
        )

        # Mock AnalysisEngine (not used directly in generate() method)
        analysis_engine = MagicMock()

        # Mock RiskEngine to always approve
        risk_engine = MagicMock()
        risk_engine.validate.return_value = RiskResult(
            approved=True,
            violations=[],
            ticker=fundamentals_ticker,
            recommendation_value_gbp=1.0,
            portfolio_value_gbp=100.0,
        )

        # Use real OpenAIClient without API key (forces template fallback)
        openai_client = OpenAIClient(api_key=None)

        return DefaultRecommendationGenerator(
            market_data_service=market_data_service,
            analysis_engine=analysis_engine,
            risk_engine=risk_engine,
            openai_client=openai_client,
            min_conviction=60,
            user_id="test_user",
        )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_thesis_within_500_characters(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY approved analysis, thesis SHALL be <= 500 characters.

        **Validates: Requirements 4.1**
        """
        generator = self._create_generator(
            price=100.0, fundamentals_ticker=analysis.ticker
        )
        recommendation = generator.generate(analysis.ticker, analysis, portfolio)

        assert len(recommendation.thesis) <= 500, (
            f"Thesis length {len(recommendation.thesis)} exceeds 500 character limit"
        )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_risks_between_2_and_5(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY approved analysis, risks SHALL have at least 2 and at most 5 items.

        **Validates: Requirements 4.1**
        """
        generator = self._create_generator(
            price=100.0, fundamentals_ticker=analysis.ticker
        )
        recommendation = generator.generate(analysis.ticker, analysis, portfolio)

        assert len(recommendation.risks) >= 2, (
            f"Recommendation has {len(recommendation.risks)} risks, expected at least 2"
        )
        assert len(recommendation.risks) <= 5, (
            f"Recommendation has {len(recommendation.risks)} risks, expected at most 5"
        )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_conviction_score_in_valid_range(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY approved analysis, ConvictionScore SHALL be in [0, 100].

        **Validates: Requirements 4.1**
        """
        generator = self._create_generator(
            price=100.0, fundamentals_ticker=analysis.ticker
        )
        recommendation = generator.generate(analysis.ticker, analysis, portfolio)

        assert 0 <= recommendation.conviction_score <= 100, (
            f"ConvictionScore {recommendation.conviction_score} not in [0, 100]"
        )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_suggested_allocation_within_bounds(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY approved analysis, suggested allocation SHALL be between £0.01 and available balance.

        **Validates: Requirements 4.1, 4.4**
        """
        generator = self._create_generator(
            price=100.0, fundamentals_ticker=analysis.ticker
        )
        recommendation = generator.generate(analysis.ticker, analysis, portfolio)

        # For non-WAIT recommendations, allocation must be in valid range
        if recommendation.action != Action.WAIT:
            assert recommendation.suggested_allocation_gbp >= 0.01, (
                f"Allocation £{recommendation.suggested_allocation_gbp} is below minimum £0.01"
            )
            assert recommendation.suggested_allocation_gbp <= portfolio.available_cash, (
                f"Allocation £{recommendation.suggested_allocation_gbp} exceeds "
                f"available balance £{portfolio.available_cash}"
            )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_holding_period_minimum_12_months_for_buy(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY Buy recommendation, holding period SHALL be >= 12 months.

        **Validates: Requirements 4.3**
        """
        generator = self._create_generator(
            price=100.0, fundamentals_ticker=analysis.ticker
        )
        recommendation = generator.generate(analysis.ticker, analysis, portfolio)

        if recommendation.action == Action.BUY:
            assert recommendation.holding_period_months >= 12, (
                f"Buy recommendation has holding period "
                f"{recommendation.holding_period_months} months, expected >= 12"
            )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_quantity_at_most_4_decimal_places(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY approved analysis, quantity SHALL have at most 4 decimal places.

        **Validates: Requirements 4.4, 13.6**
        """
        generator = self._create_generator(
            price=100.0, fundamentals_ticker=analysis.ticker
        )
        recommendation = generator.generate(analysis.ticker, analysis, portfolio)

        # Check decimal places by multiplying by 10000 and verifying it's an integer
        quantity = recommendation.quantity
        scaled = round(quantity * 10000, 8)  # Use round to handle float precision
        assert abs(scaled - round(scaled)) < 1e-6, (
            f"Quantity {quantity} has more than 4 decimal places"
        )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
    )
    @settings(max_examples=100)
    def test_required_fields_non_empty(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
    ):
        """For ANY approved analysis, all required fields SHALL be non-empty.

        Required fields: ticker, company_name, thesis, risks, action.

        **Validates: Requirements 4.5**
        """
        generator = self._create_generator(
            price=100.0, fundamentals_ticker=analysis.ticker
        )
        recommendation = generator.generate(analysis.ticker, analysis, portfolio)

        # ticker must be non-empty
        assert recommendation.ticker, (
            "ticker field is empty"
        )
        assert len(recommendation.ticker.strip()) > 0, (
            "ticker field is blank/whitespace"
        )

        # company_name must be non-empty
        assert recommendation.company_name, (
            "company_name field is empty or None"
        )
        assert len(recommendation.company_name.strip()) > 0, (
            "company_name field is blank/whitespace"
        )

        # thesis must be non-empty
        assert recommendation.thesis, (
            "thesis field is empty"
        )
        assert len(recommendation.thesis.strip()) > 0, (
            "thesis field is blank/whitespace"
        )

        # risks must be non-empty list
        assert recommendation.risks, (
            "risks field is empty"
        )
        assert all(len(r.strip()) > 0 for r in recommendation.risks), (
            "risks contains empty/blank items"
        )

        # action must be a valid Action
        assert recommendation.action is not None, (
            "action field is None"
        )
        assert recommendation.action in (Action.BUY, Action.SELL, Action.HOLD, Action.WAIT), (
            f"action {recommendation.action} is not a valid Action"
        )
