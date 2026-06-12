"""Unit tests for the RecommendationGenerator orchestration.

Tests the DefaultRecommendationGenerator which orchestrates:
MarketDataService → AnalysisEngine → RiskEngine → OpenAIClient

Requirements tested: 4.1, 4.2, 4.3, 4.4, 4.5
"""

from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from src.models.analysis import AnalysisResult, SubScores
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.models.portfolio import Portfolio, Position
from src.models.recommendation import Action, DraftRecommendation, Recommendation
from src.models.risk import RiskResult, RiskViolation
from src.services.openai_client import OpenAIClient, ThesisResult
from src.services.recommendation_generator import DefaultRecommendationGenerator


@pytest.fixture
def mock_market_data_service():
    """Create a mock MarketDataService."""
    service = MagicMock()
    # Default: return price history with current price of £100
    service.fetch_price_history.return_value = PriceHistory(
        ticker="AAPL",
        bars=[
            OHLCVBar(
                date=date(2024, 1, 15),
                open=99.0,
                high=101.0,
                low=98.0,
                close=100.0,
                volume=50000,
            )
        ],
        start_date=date(2024, 1, 15),
        end_date=date(2024, 1, 15),
    )
    service.fetch_fundamentals.return_value = Fundamentals(
        ticker="AAPL",
        pe_ratio=25.0,
        dividend_yield=0.01,
        market_cap=2_000_000_000_000.0,
        market_cap_currency="USD",
        sector="Technology",
    )
    return service


@pytest.fixture
def mock_analysis_engine():
    """Create a mock AnalysisEngine."""
    return MagicMock()


@pytest.fixture
def mock_risk_engine():
    """Create a mock RiskEngine that approves everything by default."""
    engine = MagicMock()
    engine.validate.return_value = RiskResult(
        approved=True,
        violations=[],
        ticker="AAPL",
        recommendation_value_gbp=1.0,
        portfolio_value_gbp=10.0,
    )
    return engine


@pytest.fixture
def mock_openai_client():
    """Create a mock OpenAIClient."""
    client = MagicMock(spec=OpenAIClient)
    client.generate_thesis.return_value = ThesisResult(
        thesis="Strong fundamentals and growth trajectory support a buy recommendation.",
        risks=[
            "Valuation risk: P/E above historical average",
            "Market concentration risk: large tech sector exposure",
            "Growth deceleration risk: revenue growth may slow",
        ],
        ai_generated=True,
        quantitative_data={"ticker": "AAPL", "conviction_score": 75},
    )
    return client


@pytest.fixture
def high_conviction_analysis() -> AnalysisResult:
    """Analysis result with conviction >= 70 (BUY)."""
    return AnalysisResult(
        ticker="AAPL",
        quality_score=80,
        valuation_score=70,
        trend_score=75,
        risk_score=72,
        upside_estimate=90.0,
        sub_scores=SubScores(quality=80, valuation=70, trend=75, risk=72, upside=90),
        conviction_score=75,
        skipped_assessments=[],
    )


@pytest.fixture
def moderate_conviction_analysis() -> AnalysisResult:
    """Analysis result with conviction 60-69 (HOLD)."""
    return AnalysisResult(
        ticker="MSFT",
        quality_score=65,
        valuation_score=60,
        trend_score=55,
        risk_score=65,
        upside_estimate=60.0,
        sub_scores=SubScores(quality=65, valuation=60, trend=55, risk=65, upside=60),
        conviction_score=63,
        skipped_assessments=[],
    )


@pytest.fixture
def low_conviction_analysis() -> AnalysisResult:
    """Analysis result with conviction < 60 (WAIT)."""
    return AnalysisResult(
        ticker="BAD",
        quality_score=30,
        valuation_score=35,
        trend_score=25,
        risk_score=40,
        upside_estimate=20.0,
        sub_scores=SubScores(quality=30, valuation=35, trend=25, risk=40, upside=20),
        conviction_score=32,
        skipped_assessments=[],
    )


@pytest.fixture
def sample_portfolio() -> Portfolio:
    """Portfolio with £10 available cash."""
    return Portfolio(
        user_id="test_user",
        positions=[],
        available_cash=10.0,
        total_value=10.0,
    )


@pytest.fixture
def generator(
    mock_market_data_service,
    mock_analysis_engine,
    mock_risk_engine,
    mock_openai_client,
):
    """Create a DefaultRecommendationGenerator with all mock dependencies."""
    return DefaultRecommendationGenerator(
        market_data_service=mock_market_data_service,
        analysis_engine=mock_analysis_engine,
        risk_engine=mock_risk_engine,
        openai_client=mock_openai_client,
        min_conviction=60,
        user_id="test_user",
    )


class TestWaitInCash:
    """Tests for WAIT_IN_CASH when conviction < 60."""

    def test_low_conviction_produces_wait(
        self, generator, low_conviction_analysis, sample_portfolio
    ):
        """Req 4.2: conviction < 60 should produce WAIT with £0.00."""
        result = generator.generate("BAD", low_conviction_analysis, sample_portfolio)

        assert result.action == Action.WAIT
        assert result.suggested_allocation_gbp == 0.00
        assert result.quantity == 0.0

    def test_wait_has_required_fields(
        self, generator, low_conviction_analysis, sample_portfolio
    ):
        """Req 4.5: WAIT recommendation has all required fields."""
        result = generator.generate("BAD", low_conviction_analysis, sample_portfolio)

        assert result.ticker == "BAD"
        assert result.company_name is not None
        assert result.thesis is not None
        assert len(result.thesis) > 0
        assert len(result.thesis) <= 500
        assert len(result.risks) >= 2
        assert len(result.risks) <= 5
        assert 0 <= result.conviction_score <= 100
        assert result.holding_period_months >= 1

    def test_wait_thesis_mentions_low_conviction(
        self, generator, low_conviction_analysis, sample_portfolio
    ):
        """WAIT thesis should explain why no action."""
        result = generator.generate("BAD", low_conviction_analysis, sample_portfolio)

        assert "WAIT" in result.thesis.upper() or "below" in result.thesis.lower()

    def test_conviction_exactly_59_produces_wait(self, generator, sample_portfolio):
        """Conviction of 59 is below 60 → WAIT."""
        analysis = AnalysisResult(
            ticker="TEST",
            quality_score=59,
            valuation_score=59,
            trend_score=59,
            risk_score=59,
            upside_estimate=50.0,
            sub_scores=SubScores(
                quality=59, valuation=59, trend=59, risk=59, upside=50
            ),
            conviction_score=59,
            skipped_assessments=[],
        )

        result = generator.generate("TEST", analysis, sample_portfolio)
        assert result.action == Action.WAIT
        assert result.suggested_allocation_gbp == 0.00


class TestBuyRecommendation:
    """Tests for BUY recommendations (conviction >= 70)."""

    def test_high_conviction_produces_buy(
        self, generator, high_conviction_analysis, sample_portfolio
    ):
        """Req 4.1: high conviction + risk approved → BUY."""
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert result.action == Action.BUY

    def test_buy_has_minimum_12_month_holding(
        self, generator, high_conviction_analysis, sample_portfolio
    ):
        """Req 4.3: Buy holding period must be >= 12 months."""
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert result.holding_period_months >= 12

    def test_buy_has_positive_allocation(
        self, generator, high_conviction_analysis, sample_portfolio
    ):
        """Req 4.1: Buy should have allocation between £0.01 and available balance."""
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert result.suggested_allocation_gbp >= 0.01
        assert result.suggested_allocation_gbp <= sample_portfolio.available_cash

    def test_buy_has_quantity_with_max_4_decimals(
        self, generator, high_conviction_analysis, sample_portfolio
    ):
        """Req 4.4: quantity expressed with up to 4 decimal places."""
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert result.quantity > 0
        # Check quantity has at most 4 decimal places
        qty_str = f"{result.quantity:.10f}".rstrip("0")
        if "." in qty_str:
            decimal_places = len(qty_str.split(".")[1])
            assert decimal_places <= 4

    def test_buy_has_all_required_fields(
        self, generator, high_conviction_analysis, sample_portfolio
    ):
        """Req 4.5: complete recommendation has all required fields."""
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert result.ticker == "AAPL"
        assert result.company_name is not None and len(result.company_name) > 0
        assert result.thesis is not None and len(result.thesis) > 0
        assert len(result.thesis) <= 500
        assert len(result.risks) >= 2
        assert len(result.risks) <= 5
        assert 0 <= result.conviction_score <= 100
        assert result.suggested_allocation_gbp >= 0.01
        assert result.holding_period_months >= 12
        assert result.action == Action.BUY
        assert result.quantity > 0

    def test_buy_thesis_from_openai(
        self, generator, high_conviction_analysis, sample_portfolio, mock_openai_client
    ):
        """Should use OpenAI client for thesis generation."""
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        mock_openai_client.generate_thesis.assert_called_once()
        assert result.ai_generated is True


class TestHoldRecommendation:
    """Tests for HOLD recommendations (conviction 60-69)."""

    def test_moderate_conviction_produces_hold(
        self, generator, moderate_conviction_analysis, sample_portfolio
    ):
        """Conviction 60-69 should produce HOLD."""
        result = generator.generate(
            "MSFT", moderate_conviction_analysis, sample_portfolio
        )

        assert result.action == Action.HOLD

    def test_hold_has_valid_allocation(
        self, generator, moderate_conviction_analysis, sample_portfolio
    ):
        """HOLD should have valid allocation within bounds."""
        result = generator.generate(
            "MSFT", moderate_conviction_analysis, sample_portfolio
        )

        assert result.suggested_allocation_gbp >= 0.01
        assert result.suggested_allocation_gbp <= sample_portfolio.available_cash

    def test_hold_has_holding_period(
        self, generator, moderate_conviction_analysis, sample_portfolio
    ):
        """HOLD should have a holding period >= 1 month."""
        result = generator.generate(
            "MSFT", moderate_conviction_analysis, sample_portfolio
        )

        assert result.holding_period_months >= 1


class TestRiskEngineIntegration:
    """Tests for risk engine rejection handling."""

    def test_risk_rejection_produces_wait(
        self,
        mock_market_data_service,
        mock_analysis_engine,
        mock_openai_client,
        high_conviction_analysis,
        sample_portfolio,
    ):
        """When risk engine rejects, should produce WAIT."""
        risk_engine = MagicMock()
        risk_engine.validate.return_value = RiskResult(
            approved=False,
            violations=[
                RiskViolation(
                    rule="max_position_pct",
                    description="Position exceeds 50% of account",
                    computed_value=60.0,
                    threshold=50.0,
                )
            ],
            ticker="AAPL",
            recommendation_value_gbp=6.0,
            portfolio_value_gbp=10.0,
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=mock_analysis_engine,
            risk_engine=risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert result.action == Action.WAIT
        assert result.suggested_allocation_gbp == 0.00
        assert len(result.risk_violations) > 0

    def test_risk_rejection_records_violations(
        self,
        mock_market_data_service,
        mock_analysis_engine,
        mock_openai_client,
        high_conviction_analysis,
        sample_portfolio,
    ):
        """Risk violations should be recorded in the recommendation."""
        risk_engine = MagicMock()
        risk_engine.validate.return_value = RiskResult(
            approved=False,
            violations=[
                RiskViolation(
                    rule="max_position_pct",
                    description="Position too large",
                    computed_value=60.0,
                    threshold=50.0,
                ),
                RiskViolation(
                    rule="cash_reserve_pct",
                    description="Cash reserve too low",
                    computed_value=5.0,
                    threshold=10.0,
                ),
            ],
            ticker="AAPL",
            recommendation_value_gbp=6.0,
            portfolio_value_gbp=10.0,
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=mock_analysis_engine,
            risk_engine=risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert len(result.risk_violations) == 2
        assert result.risk_violations[0]["rule"] == "max_position_pct"
        assert result.risk_violations[1]["rule"] == "cash_reserve_pct"


class TestQuantityCalculation:
    """Tests for quantity = allocation / current_price, rounded to 4 decimals."""

    def test_quantity_calculation_basic(
        self, generator, high_conviction_analysis, sample_portfolio
    ):
        """Quantity should be allocation / current_price."""
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        # Current price is £100 from mock, so quantity = allocation / 100
        expected_quantity = round(
            result.suggested_allocation_gbp / 100.0, 4
        )
        assert result.quantity == expected_quantity

    def test_quantity_with_low_price(
        self,
        mock_analysis_engine,
        mock_risk_engine,
        mock_openai_client,
        high_conviction_analysis,
        sample_portfolio,
    ):
        """Low price should give more shares."""
        market_data = MagicMock()
        market_data.fetch_price_history.return_value = PriceHistory(
            ticker="CHEAP",
            bars=[
                OHLCVBar(
                    date=date(2024, 1, 15),
                    open=0.5,
                    high=0.6,
                    low=0.4,
                    close=0.50,
                    volume=100000,
                )
            ],
            start_date=date(2024, 1, 15),
            end_date=date(2024, 1, 15),
        )
        market_data.fetch_fundamentals.return_value = Fundamentals(ticker="CHEAP")

        generator = DefaultRecommendationGenerator(
            market_data_service=market_data,
            analysis_engine=mock_analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        result = generator.generate("CHEAP", high_conviction_analysis, sample_portfolio)

        # With price of £0.50, quantity should be much higher
        assert result.quantity > 0
        expected = round(result.suggested_allocation_gbp / 0.50, 4)
        assert result.quantity == expected


class TestAllocationCalculation:
    """Tests for allocation scaling based on conviction."""

    def test_allocation_within_bounds(
        self, generator, high_conviction_analysis, sample_portfolio
    ):
        """Allocation should be between £0.01 and available cash."""
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert result.suggested_allocation_gbp >= 0.01
        assert result.suggested_allocation_gbp <= sample_portfolio.available_cash

    def test_higher_conviction_gives_higher_allocation(
        self,
        mock_market_data_service,
        mock_analysis_engine,
        mock_risk_engine,
        mock_openai_client,
        sample_portfolio,
    ):
        """Higher conviction should produce larger allocation."""
        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=mock_analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        analysis_70 = AnalysisResult(
            ticker="A",
            quality_score=70,
            valuation_score=70,
            trend_score=70,
            risk_score=70,
            upside_estimate=70.0,
            sub_scores=SubScores(
                quality=70, valuation=70, trend=70, risk=70, upside=70
            ),
            conviction_score=70,
            skipped_assessments=[],
        )

        analysis_90 = AnalysisResult(
            ticker="B",
            quality_score=90,
            valuation_score=90,
            trend_score=90,
            risk_score=90,
            upside_estimate=90.0,
            sub_scores=SubScores(
                quality=90, valuation=90, trend=90, risk=90, upside=90
            ),
            conviction_score=90,
            skipped_assessments=[],
        )

        result_70 = generator.generate("A", analysis_70, sample_portfolio)
        result_90 = generator.generate("B", analysis_90, sample_portfolio)

        assert result_90.suggested_allocation_gbp > result_70.suggested_allocation_gbp

    def test_allocation_with_zero_cash(
        self,
        mock_market_data_service,
        mock_analysis_engine,
        mock_risk_engine,
        mock_openai_client,
        high_conviction_analysis,
    ):
        """With zero cash, allocation should be £0.01 (minimum)."""
        portfolio = Portfolio(
            user_id="test_user",
            positions=[],
            available_cash=0.0,
            total_value=5.0,
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=mock_analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        result = generator.generate("AAPL", high_conviction_analysis, portfolio)

        # With 0 cash, allocation should be minimum £0.01
        assert result.suggested_allocation_gbp == 0.01


class TestThesisConstraints:
    """Tests for thesis and risks constraints."""

    def test_thesis_max_500_chars(
        self,
        mock_market_data_service,
        mock_analysis_engine,
        mock_risk_engine,
        high_conviction_analysis,
        sample_portfolio,
    ):
        """Thesis should never exceed 500 characters."""
        long_thesis = "A" * 1000
        openai_client = MagicMock(spec=OpenAIClient)
        openai_client.generate_thesis.return_value = ThesisResult(
            thesis=long_thesis,
            risks=["Risk 1", "Risk 2"],
            ai_generated=True,
            quantitative_data={},
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=mock_analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert len(result.thesis) <= 500

    def test_risks_minimum_two(
        self,
        mock_market_data_service,
        mock_analysis_engine,
        mock_risk_engine,
        high_conviction_analysis,
        sample_portfolio,
    ):
        """Should always have at least 2 risks."""
        openai_client = MagicMock(spec=OpenAIClient)
        openai_client.generate_thesis.return_value = ThesisResult(
            thesis="Short thesis.",
            risks=["Only one risk"],
            ai_generated=True,
            quantitative_data={},
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=mock_analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert len(result.risks) >= 2

    def test_risks_maximum_five(
        self,
        mock_market_data_service,
        mock_analysis_engine,
        mock_risk_engine,
        high_conviction_analysis,
        sample_portfolio,
    ):
        """Should cap risks at 5."""
        openai_client = MagicMock(spec=OpenAIClient)
        openai_client.generate_thesis.return_value = ThesisResult(
            thesis="Test thesis.",
            risks=[f"Risk {i}" for i in range(10)],
            ai_generated=True,
            quantitative_data={},
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=mock_analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert len(result.risks) <= 5


class TestOrchestration:
    """Tests for the correct orchestration order."""

    def test_fetches_price_for_allocation(
        self, generator, high_conviction_analysis, sample_portfolio, mock_market_data_service
    ):
        """Should fetch price history to get current price for quantity calculation."""
        generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        mock_market_data_service.fetch_price_history.assert_called()

    def test_calls_risk_engine_with_draft(
        self, generator, high_conviction_analysis, sample_portfolio, mock_risk_engine
    ):
        """Should call risk engine with a DraftRecommendation."""
        generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        mock_risk_engine.validate.assert_called_once()
        call_args = mock_risk_engine.validate.call_args
        draft = call_args[0][0]
        portfolio = call_args[0][1]

        assert isinstance(draft, DraftRecommendation)
        assert draft.ticker == "AAPL"
        assert isinstance(portfolio, Portfolio)

    def test_calls_openai_after_risk_approval(
        self, generator, high_conviction_analysis, sample_portfolio, mock_openai_client
    ):
        """Should call OpenAI for thesis after risk approval."""
        generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        mock_openai_client.generate_thesis.assert_called_once()

    def test_skips_openai_on_low_conviction(
        self, generator, low_conviction_analysis, sample_portfolio, mock_openai_client
    ):
        """Should NOT call OpenAI when conviction < threshold."""
        generator.generate("BAD", low_conviction_analysis, sample_portfolio)

        mock_openai_client.generate_thesis.assert_not_called()

    def test_skips_openai_on_risk_rejection(
        self,
        mock_market_data_service,
        mock_analysis_engine,
        mock_openai_client,
        high_conviction_analysis,
        sample_portfolio,
    ):
        """Should NOT call OpenAI when risk engine rejects."""
        risk_engine = MagicMock()
        risk_engine.validate.return_value = RiskResult(
            approved=False,
            violations=[
                RiskViolation(
                    rule="max_position_pct",
                    description="Too large",
                    computed_value=60.0,
                    threshold=50.0,
                )
            ],
            ticker="AAPL",
            recommendation_value_gbp=6.0,
            portfolio_value_gbp=10.0,
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=mock_analysis_engine,
            risk_engine=risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        mock_openai_client.generate_thesis.assert_not_called()


class TestEdgeCases:
    """Tests for edge cases and error handling."""

    def test_conviction_exactly_60_produces_hold(self, generator, sample_portfolio):
        """Conviction of exactly 60 should produce HOLD (not WAIT)."""
        analysis = AnalysisResult(
            ticker="TEST",
            quality_score=60,
            valuation_score=60,
            trend_score=60,
            risk_score=60,
            upside_estimate=50.0,
            sub_scores=SubScores(
                quality=60, valuation=60, trend=60, risk=60, upside=50
            ),
            conviction_score=60,
            skipped_assessments=[],
        )

        result = generator.generate("TEST", analysis, sample_portfolio)
        assert result.action == Action.HOLD

    def test_conviction_exactly_70_produces_buy(self, generator, sample_portfolio):
        """Conviction of exactly 70 should produce BUY."""
        analysis = AnalysisResult(
            ticker="TEST",
            quality_score=70,
            valuation_score=70,
            trend_score=70,
            risk_score=70,
            upside_estimate=70.0,
            sub_scores=SubScores(
                quality=70, valuation=70, trend=70, risk=70, upside=70
            ),
            conviction_score=70,
            skipped_assessments=[],
        )

        result = generator.generate("TEST", analysis, sample_portfolio)
        assert result.action == Action.BUY
        assert result.holding_period_months >= 12

    def test_handles_price_fetch_error_gracefully(
        self,
        mock_analysis_engine,
        mock_risk_engine,
        mock_openai_client,
        high_conviction_analysis,
        sample_portfolio,
    ):
        """Should handle price fetch errors without crashing."""
        market_data = MagicMock()
        market_data.fetch_price_history.side_effect = Exception("Network error")
        market_data.fetch_fundamentals.return_value = Fundamentals(ticker="AAPL")

        generator = DefaultRecommendationGenerator(
            market_data_service=market_data,
            analysis_engine=mock_analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        # Should not raise, should use fallback price
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)
        assert result is not None

    def test_recommendation_has_unique_id(
        self, generator, high_conviction_analysis, sample_portfolio
    ):
        """Each recommendation should have a unique ID."""
        result1 = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)
        result2 = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert result1.recommendation_id != result2.recommendation_id

    def test_sub_scores_included_in_recommendation(
        self, generator, high_conviction_analysis, sample_portfolio
    ):
        """Recommendation should include analysis sub-scores."""
        result = generator.generate("AAPL", high_conviction_analysis, sample_portfolio)

        assert "quality" in result.sub_scores
        assert "valuation" in result.sub_scores
        assert "trend" in result.sub_scores
        assert "risk" in result.sub_scores
        assert result.sub_scores["quality"] == 80
        assert result.sub_scores["valuation"] == 70


class TestBatchOrchestration:
    """Tests for generate_recommendations batch method (task 10.3)."""

    def test_empty_watchlist_produces_wait_in_cash(
        self, generator, sample_portfolio
    ):
        """Empty watchlist should produce WAIT_IN_CASH."""
        results = generator.generate_recommendations([], sample_portfolio)

        assert len(results) == 1
        assert results[0].action == Action.WAIT
        assert results[0].suggested_allocation_gbp == 0.00
        assert results[0].ticker == "CASH"

    def test_all_below_threshold_produces_wait_in_cash(
        self,
        mock_market_data_service,
        mock_risk_engine,
        mock_openai_client,
        sample_portfolio,
    ):
        """When all tickers score below threshold, produces single WAIT_IN_CASH."""
        analysis_engine = MagicMock()
        analysis_engine.analyse.return_value = AnalysisResult(
            ticker="LOW",
            quality_score=30,
            valuation_score=35,
            trend_score=25,
            risk_score=40,
            upside_estimate=20.0,
            sub_scores=SubScores(quality=30, valuation=35, trend=25, risk=40, upside=20),
            conviction_score=32,
            skipped_assessments=[],
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        results = generator.generate_recommendations(
            ["LOW1", "LOW2", "LOW3"], sample_portfolio
        )

        assert len(results) == 1
        assert results[0].action == Action.WAIT
        assert results[0].suggested_allocation_gbp == 0.00
        assert results[0].ticker == "CASH"

    def test_qualifying_ticker_produces_recommendation(
        self,
        mock_market_data_service,
        mock_risk_engine,
        mock_openai_client,
        sample_portfolio,
    ):
        """Ticker scoring >= threshold should produce a recommendation."""
        analysis_engine = MagicMock()
        analysis_engine.analyse.return_value = AnalysisResult(
            ticker="AAPL",
            quality_score=80,
            valuation_score=75,
            trend_score=70,
            risk_score=72,
            upside_estimate=90.0,
            sub_scores=SubScores(quality=80, valuation=75, trend=70, risk=72, upside=90),
            conviction_score=75,
            skipped_assessments=[],
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        results = generator.generate_recommendations(["AAPL"], sample_portfolio)

        assert len(results) == 1
        assert results[0].ticker == "AAPL"
        assert results[0].action in (Action.BUY, Action.HOLD)
        assert results[0].suggested_allocation_gbp > 0

    def test_mixed_convictions_only_processes_qualifying(
        self,
        mock_market_data_service,
        mock_risk_engine,
        mock_openai_client,
        sample_portfolio,
    ):
        """Only tickers with conviction >= threshold should be fully processed."""
        analysis_engine = MagicMock()

        def side_effect(ticker, ph, fund):
            if ticker == "HIGH":
                return AnalysisResult(
                    ticker="HIGH",
                    quality_score=80,
                    valuation_score=75,
                    trend_score=70,
                    risk_score=72,
                    upside_estimate=90.0,
                    sub_scores=SubScores(quality=80, valuation=75, trend=70, risk=72, upside=90),
                    conviction_score=75,
                    skipped_assessments=[],
                )
            else:
                return AnalysisResult(
                    ticker=ticker,
                    quality_score=30,
                    valuation_score=35,
                    trend_score=25,
                    risk_score=40,
                    upside_estimate=20.0,
                    sub_scores=SubScores(quality=30, valuation=35, trend=25, risk=40, upside=20),
                    conviction_score=32,
                    skipped_assessments=[],
                )

        analysis_engine.analyse.side_effect = side_effect

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        results = generator.generate_recommendations(
            ["LOW1", "HIGH", "LOW2"], sample_portfolio
        )

        assert len(results) == 1
        assert results[0].ticker == "HIGH"

    def test_market_data_error_skips_ticker(
        self,
        mock_risk_engine,
        mock_openai_client,
        sample_portfolio,
    ):
        """Ticker with market data error should be skipped."""
        market_data = MagicMock()
        market_data.fetch_price_history.side_effect = Exception("Network error")

        analysis_engine = MagicMock()

        generator = DefaultRecommendationGenerator(
            market_data_service=market_data,
            analysis_engine=analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        results = generator.generate_recommendations(["FAIL"], sample_portfolio)

        # Should produce WAIT since no tickers could be analysed
        assert len(results) == 1
        assert results[0].action == Action.WAIT
        assert results[0].suggested_allocation_gbp == 0.00

    def test_orchestration_calls_services_in_order(
        self,
        mock_market_data_service,
        mock_risk_engine,
        mock_openai_client,
        sample_portfolio,
    ):
        """Should call MarketData → Analysis → Risk → OpenAI in correct order."""
        analysis_engine = MagicMock()
        analysis_engine.analyse.return_value = AnalysisResult(
            ticker="AAPL",
            quality_score=80,
            valuation_score=75,
            trend_score=70,
            risk_score=72,
            upside_estimate=90.0,
            sub_scores=SubScores(quality=80, valuation=75, trend=70, risk=72, upside=90),
            conviction_score=75,
            skipped_assessments=[],
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        generator.generate_recommendations(["AAPL"], sample_portfolio)

        # Verify MarketDataService was called
        mock_market_data_service.fetch_price_history.assert_called()
        mock_market_data_service.fetch_fundamentals.assert_called()

        # Verify AnalysisEngine was called
        analysis_engine.analyse.assert_called_once()

        # Verify RiskEngine was called
        mock_risk_engine.validate.assert_called_once()

        # Verify OpenAI was called
        mock_openai_client.generate_thesis.assert_called_once()

    def test_risk_rejected_ticker_becomes_wait(
        self,
        mock_market_data_service,
        mock_openai_client,
        sample_portfolio,
    ):
        """Ticker rejected by risk engine should produce WAIT recommendation."""
        analysis_engine = MagicMock()
        analysis_engine.analyse.return_value = AnalysisResult(
            ticker="AAPL",
            quality_score=80,
            valuation_score=75,
            trend_score=70,
            risk_score=72,
            upside_estimate=90.0,
            sub_scores=SubScores(quality=80, valuation=75, trend=70, risk=72, upside=90),
            conviction_score=75,
            skipped_assessments=[],
        )

        risk_engine = MagicMock()
        risk_engine.validate.return_value = RiskResult(
            approved=False,
            violations=[
                RiskViolation(
                    rule="max_position_pct",
                    description="Position too large",
                    computed_value=60.0,
                    threshold=50.0,
                )
            ],
            ticker="AAPL",
            recommendation_value_gbp=6.0,
            portfolio_value_gbp=10.0,
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=analysis_engine,
            risk_engine=risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        results = generator.generate_recommendations(["AAPL"], sample_portfolio)

        assert len(results) == 1
        assert results[0].action == Action.WAIT
        assert results[0].suggested_allocation_gbp == 0.00

    def test_recommendation_fields_completeness(
        self,
        mock_market_data_service,
        mock_risk_engine,
        mock_openai_client,
        sample_portfolio,
    ):
        """All recommendation fields must be non-empty (Req 4.5)."""
        analysis_engine = MagicMock()
        analysis_engine.analyse.return_value = AnalysisResult(
            ticker="AAPL",
            quality_score=80,
            valuation_score=75,
            trend_score=70,
            risk_score=72,
            upside_estimate=90.0,
            sub_scores=SubScores(quality=80, valuation=75, trend=70, risk=72, upside=90),
            conviction_score=75,
            skipped_assessments=[],
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        results = generator.generate_recommendations(["AAPL"], sample_portfolio)

        assert len(results) == 1
        rec = results[0]

        # All required fields must be non-empty
        assert rec.ticker and len(rec.ticker) > 0
        assert rec.company_name and len(rec.company_name) > 0
        assert rec.thesis and len(rec.thesis) > 0
        assert len(rec.thesis) <= 500
        assert len(rec.risks) >= 2
        assert len(rec.risks) <= 5
        assert all(len(r) > 0 for r in rec.risks)
        assert 0 <= rec.conviction_score <= 100
        assert rec.suggested_allocation_gbp >= 0.01
        assert rec.suggested_allocation_gbp <= sample_portfolio.available_cash
        assert rec.holding_period_months >= 12  # BUY → ≥12 months
        assert rec.action in (Action.BUY, Action.HOLD, Action.SELL, Action.WAIT)
        assert rec.quantity > 0
        # Quantity has ≤ 4 decimal places
        qty_str = f"{rec.quantity:.10f}".rstrip("0")
        if "." in qty_str:
            assert len(qty_str.split(".")[1]) <= 4

    def test_buy_recommendation_holding_period(
        self,
        mock_market_data_service,
        mock_risk_engine,
        mock_openai_client,
        sample_portfolio,
    ):
        """Buy recommendations must have holding period ≥ 12 months (Req 4.3)."""
        analysis_engine = MagicMock()
        analysis_engine.analyse.return_value = AnalysisResult(
            ticker="AAPL",
            quality_score=85,
            valuation_score=80,
            trend_score=75,
            risk_score=78,
            upside_estimate=95.0,
            sub_scores=SubScores(quality=85, valuation=80, trend=75, risk=78, upside=95),
            conviction_score=80,
            skipped_assessments=[],
        )

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        results = generator.generate_recommendations(["AAPL"], sample_portfolio)

        assert len(results) == 1
        assert results[0].action == Action.BUY
        assert results[0].holding_period_months >= 12

    def test_multiple_qualifying_tickers(
        self,
        mock_market_data_service,
        mock_risk_engine,
        mock_openai_client,
        sample_portfolio,
    ):
        """Multiple qualifying tickers should produce multiple recommendations."""
        analysis_engine = MagicMock()

        call_count = [0]

        def analyse_side_effect(ticker, ph, fund):
            call_count[0] += 1
            return AnalysisResult(
                ticker=ticker,
                quality_score=80,
                valuation_score=75,
                trend_score=70,
                risk_score=72,
                upside_estimate=90.0,
                sub_scores=SubScores(quality=80, valuation=75, trend=70, risk=72, upside=90),
                conviction_score=75,
                skipped_assessments=[],
            )

        analysis_engine.analyse.side_effect = analyse_side_effect

        generator = DefaultRecommendationGenerator(
            market_data_service=mock_market_data_service,
            analysis_engine=analysis_engine,
            risk_engine=mock_risk_engine,
            openai_client=mock_openai_client,
            min_conviction=60,
            user_id="test_user",
        )

        results = generator.generate_recommendations(
            ["AAPL", "MSFT", "GOOG"], sample_portfolio
        )

        assert len(results) == 3
        tickers = {r.ticker for r in results}
        assert "AAPL" in tickers
        assert "MSFT" in tickers
        assert "GOOG" in tickers
