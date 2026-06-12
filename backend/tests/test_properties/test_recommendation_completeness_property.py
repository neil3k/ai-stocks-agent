"""Property-based tests for recommendation field completeness and constraints.

# Feature: ai-stock-trading-agent, Property 5: Recommendation field completeness and constraints

**Validates: Requirements 4.1, 4.3, 4.4, 4.5, 13.6**

Property 5: Recommendation field completeness and constraints
- For ANY valid input (various conviction scores, portfolios, analyses), the output
  recommendation always has: non-empty ticker, non-empty thesis ≤500 chars, 2-5 risks,
  conviction 0-100, allocation ≥0.01 (or 0.00 for WAIT), holding_period ≥1, valid action,
  quantity with ≤4 decimal places.
- Buy recommendations have holding_period ≥ 12 months.
- Allocations use fractional shares up to 4 decimal places.
- All required fields are non-empty before presenting the recommendation.
"""

from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st

from src.models.analysis import AnalysisResult, SubScores
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.models.portfolio import Portfolio, Position
from src.models.recommendation import Action, Recommendation
from src.models.risk import RiskResult
from src.services.openai_client import OpenAIClient, ThesisResult
from src.services.recommendation_generator import DefaultRecommendationGenerator


# --- Hypothesis Strategies ---

ticker_st = st.sampled_from([
    "AAPL", "MSFT", "GOOGL", "AMZN", "VWRL.L", "HSBA.L", "TSLA", "META",
])

# Conviction score: must be 1-100 (AnalysisResult field constraint)
conviction_score_st = st.integers(min_value=1, max_value=100)

# Optional sub-scores (1-100 or None)
optional_score_st = st.one_of(st.none(), st.integers(min_value=1, max_value=100))

# Optional upside estimate
optional_upside_st = st.one_of(
    st.none(),
    st.floats(min_value=-50.0, max_value=500.0, allow_nan=False, allow_infinity=False),
)

# Available cash: positive amount representing GBP balance
available_cash_st = st.floats(
    min_value=0.50, max_value=10000.0, allow_nan=False, allow_infinity=False
)

# Current price for the stock (used in mock price history)
current_price_st = st.floats(
    min_value=0.10, max_value=5000.0, allow_nan=False, allow_infinity=False
)

# Number of existing positions (0-3)
num_positions_st = st.integers(min_value=0, max_value=2)


@st.composite
def analysis_result_st(draw):
    """Generate arbitrary AnalysisResult instances."""
    ticker = draw(ticker_st)
    quality_score = draw(optional_score_st)
    valuation_score = draw(optional_score_st)
    trend_score = draw(optional_score_st)
    risk_score = draw(optional_score_st)
    upside_estimate = draw(optional_upside_st)
    conviction_score = draw(conviction_score_st)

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
        skipped_assessments=[],
    )


@st.composite
def portfolio_st(draw):
    """Generate arbitrary Portfolio instances with valid state."""
    available_cash = draw(available_cash_st)
    num_positions = draw(num_positions_st)

    positions = []
    positions_value = 0.0
    position_tickers = ["AAPL", "MSFT", "GOOGL"]
    for i in range(num_positions):
        pos_value = draw(
            st.floats(min_value=0.10, max_value=500.0, allow_nan=False, allow_infinity=False)
        )
        positions.append(Position(
            ticker=position_tickers[i],
            quantity=round(pos_value / 100.0, 4),
            average_cost=100.0,
            current_price=100.0,
            current_value=pos_value,
        ))
        positions_value += pos_value

    total_value = available_cash + positions_value

    return Portfolio(
        user_id="test_user",
        positions=positions,
        available_cash=available_cash,
        total_value=total_value,
    )


def _make_mock_market_data_service(current_price: float):
    """Create a mock MarketDataService that returns a price history with given price."""
    mock_service = MagicMock()

    price_history = PriceHistory(
        ticker="MOCK",
        bars=[OHLCVBar(
            date=date(2024, 1, 15),
            open=current_price,
            high=current_price * 1.01,
            low=current_price * 0.99,
            close=current_price,
            volume=100000,
        )],
        start_date=date(2024, 1, 15),
        end_date=date(2024, 1, 15),
    )
    mock_service.fetch_price_history.return_value = price_history
    mock_service.fetch_fundamentals.return_value = Fundamentals(ticker="MOCK")
    return mock_service


def _make_mock_analysis_engine():
    """Create a mock AnalysisEngine (not used directly by generate())."""
    return MagicMock()


def _make_mock_risk_engine(approved: bool = True):
    """Create a mock RiskEngine that approves or rejects."""
    mock_engine = MagicMock()
    mock_engine.validate.return_value = RiskResult(
        approved=approved,
        violations=[],
        ticker="MOCK",
        recommendation_value_gbp=1.0,
        portfolio_value_gbp=10.0,
    )
    return mock_engine


def _make_mock_openai_client():
    """Create a mock OpenAIClient that returns a valid thesis result."""
    mock_client = MagicMock()
    mock_client.generate_thesis.return_value = ThesisResult(
        thesis="This is a valid investment thesis for testing purposes with data points.",
        risks=[
            "Market risk: general downturn could affect returns",
            "Valuation risk: current P/E is above historical average",
            "Sector risk: competitive pressures in the industry",
        ],
        ai_generated=False,
        quantitative_data={"ticker": "MOCK", "conviction_score": 75},
    )
    return mock_client


def _count_decimal_places(value: float) -> int:
    """Count the number of decimal places in a float value."""
    # Convert to string and count digits after decimal point
    str_val = f"{value:.10f}".rstrip("0")
    if "." in str_val:
        return len(str_val.split(".")[1])
    return 0


# --- Property Tests ---


class TestRecommendationFieldCompleteness:
    """Property 5: Recommendation field completeness and constraints.

    **Validates: Requirements 4.1, 4.3, 4.4, 4.5, 13.6**
    """

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_ticker_always_non_empty(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY valid input, the output recommendation SHALL have a non-empty ticker.

        **Validates: Requirements 4.1, 4.5**
        """
        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        assert isinstance(rec, Recommendation)
        assert rec.ticker is not None
        assert len(rec.ticker) > 0

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_thesis_non_empty_and_within_500_chars(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY valid input, the output recommendation SHALL have a non-empty thesis
        with at most 500 characters.

        **Validates: Requirements 4.1, 4.5**
        """
        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        assert rec.thesis is not None
        assert len(rec.thesis) > 0, "Thesis must be non-empty"
        assert len(rec.thesis) <= 500, (
            f"Thesis length {len(rec.thesis)} exceeds 500 chars"
        )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_risks_between_2_and_5(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY valid input, the output recommendation SHALL have between 2 and 5 risks.

        **Validates: Requirements 4.1, 4.5**
        """
        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        assert isinstance(rec.risks, list)
        assert len(rec.risks) >= 2, (
            f"Expected at least 2 risks, got {len(rec.risks)}"
        )
        assert len(rec.risks) <= 5, (
            f"Expected at most 5 risks, got {len(rec.risks)}"
        )
        # All risks must be non-empty strings
        for risk in rec.risks:
            assert isinstance(risk, str)
            assert len(risk) > 0, "Each risk must be non-empty"

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_conviction_score_between_0_and_100(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY valid input, the output recommendation SHALL have a conviction score
        between 0 and 100 inclusive.

        **Validates: Requirements 4.1**
        """
        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        assert 0 <= rec.conviction_score <= 100

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_allocation_constraints(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY valid input, the allocation SHALL be ≥ £0.01 for non-WAIT actions,
        or £0.00 for WAIT actions.

        **Validates: Requirements 4.1, 4.4**
        """
        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        if rec.action == Action.WAIT:
            assert rec.suggested_allocation_gbp == 0.00, (
                f"WAIT action should have £0.00 allocation, got £{rec.suggested_allocation_gbp}"
            )
        else:
            assert rec.suggested_allocation_gbp >= 0.01, (
                f"Non-WAIT action should have allocation ≥ £0.01, "
                f"got £{rec.suggested_allocation_gbp}"
            )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_holding_period_minimum_1_month(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY valid input, the holding period SHALL be at least 1 month.

        **Validates: Requirements 4.1**
        """
        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        assert rec.holding_period_months >= 1, (
            f"Holding period must be at least 1 month, got {rec.holding_period_months}"
        )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_buy_holding_period_minimum_12_months(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY Buy recommendation, the holding period SHALL be at least 12 months.

        **Validates: Requirements 4.3**
        """
        # Only test cases that produce a BUY action (conviction >= 70)
        assume(analysis.conviction_score >= 70)

        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        if rec.action == Action.BUY:
            assert rec.holding_period_months >= 12, (
                f"BUY holding period must be at least 12 months, "
                f"got {rec.holding_period_months}"
            )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_valid_action(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY valid input, the action SHALL be one of BUY, SELL, HOLD, or WAIT.

        **Validates: Requirements 4.1**
        """
        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        assert rec.action in (Action.BUY, Action.SELL, Action.HOLD, Action.WAIT), (
            f"Action must be BUY/SELL/HOLD/WAIT, got {rec.action}"
        )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_quantity_max_4_decimal_places(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY valid input, the quantity SHALL have at most 4 decimal places
        (fractional shares precision).

        **Validates: Requirements 4.4, 13.6**
        """
        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        # Verify quantity has at most 4 decimal places
        # Multiply by 10000, and check it's effectively an integer
        quantity_scaled = rec.quantity * 10000
        assert abs(quantity_scaled - round(quantity_scaled)) < 1e-6, (
            f"Quantity {rec.quantity} has more than 4 decimal places"
        )

    @given(
        analysis=analysis_result_st(),
        portfolio=portfolio_st(),
        current_price=current_price_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_all_required_fields_non_empty(
        self,
        analysis: AnalysisResult,
        portfolio: Portfolio,
        current_price: float,
    ):
        """For ANY valid input, ALL required fields SHALL be non-empty before presenting
        the recommendation for human approval.

        **Validates: Requirements 4.5**
        """
        generator = DefaultRecommendationGenerator(
            market_data_service=_make_mock_market_data_service(current_price),
            analysis_engine=_make_mock_analysis_engine(),
            risk_engine=_make_mock_risk_engine(approved=True),
            openai_client=_make_mock_openai_client(),
        )

        rec = generator.generate(analysis.ticker, analysis, portfolio)

        # All required fields must be present and non-empty
        assert rec.recommendation_id is not None and len(rec.recommendation_id) > 0
        assert rec.ticker is not None and len(rec.ticker) > 0
        assert rec.action is not None
        assert rec.conviction_score is not None
        assert rec.suggested_allocation_gbp is not None
        assert rec.quantity is not None
        assert rec.holding_period_months is not None
        assert rec.thesis is not None and len(rec.thesis) > 0
        assert rec.risks is not None and len(rec.risks) >= 1
        assert rec.company_name is not None and len(rec.company_name) > 0
