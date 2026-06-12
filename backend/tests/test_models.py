"""Tests for shared data models."""

from datetime import date, datetime

import pytest
from pydantic import ValidationError

from src.models.analysis import AnalysisResult, SubScores
from src.models.market_data import Fundamentals, OHLCVBar, PriceHistory
from src.models.portfolio import Portfolio, Position
from src.models.recommendation import (
    Action,
    DraftRecommendation,
    OrderStatus,
    Recommendation,
    RecommendationStatus,
)
from src.models.risk import RiskResult, RiskViolation
from src.models.trading import (
    Order,
    OrderResult,
    OrderSide,
    OrderType,
    PaperTrade,
    PaperTradeStatus,
    TimeValidity,
)


class TestPriceHistory:
    def test_valid_price_history(self):
        bar = OHLCVBar(
            date=date(2024, 1, 15),
            open=94.5,
            high=95.8,
            low=94.2,
            close=95.2,
            volume=125000,
        )
        history = PriceHistory(
            ticker="VWRL.L",
            bars=[bar],
            start_date=date(2024, 1, 15),
            end_date=date(2024, 1, 15),
        )
        assert history.ticker == "VWRL.L"
        assert len(history.bars) == 1
        assert history.bars[0].close == 95.2

    def test_empty_bars_allowed(self):
        history = PriceHistory(
            ticker="AAPL",
            bars=[],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 1),
        )
        assert history.bars == []


class TestFundamentals:
    def test_all_fields_optional(self):
        fundamentals = Fundamentals(ticker="AAPL")
        assert fundamentals.pe_ratio is None
        assert fundamentals.dividend_yield is None
        assert fundamentals.market_cap is None

    def test_full_fundamentals(self):
        fundamentals = Fundamentals(
            ticker="AAPL",
            pe_ratio=28.5,
            ps_ratio=7.2,
            dividend_yield=0.005,
            market_cap=2800000000000.0,
            market_cap_currency="USD",
            revenue_growth_3y=0.08,
            net_profit_margin=0.25,
            return_on_equity=0.45,
            sector="Technology",
        )
        assert fundamentals.pe_ratio == 28.5
        assert fundamentals.market_cap_currency == "USD"


class TestAnalysisResult:
    def test_valid_analysis_result(self):
        result = AnalysisResult(
            ticker="AAPL",
            sub_scores=SubScores(quality=80, valuation=65, trend=72, risk=58, upside=70),
            conviction_score=69,
        )
        assert result.conviction_score == 69
        assert result.sub_scores.quality == 80

    def test_sub_scores_out_of_range(self):
        with pytest.raises(ValidationError):
            SubScores(quality=101)

    def test_sub_scores_below_minimum(self):
        with pytest.raises(ValidationError):
            SubScores(quality=0)

    def test_conviction_score_bounds(self):
        with pytest.raises(ValidationError):
            AnalysisResult(
                ticker="AAPL",
                sub_scores=SubScores(),
                conviction_score=101,
            )

    def test_skipped_assessments(self):
        result = AnalysisResult(
            ticker="AAPL",
            sub_scores=SubScores(quality=80, trend=72),
            conviction_score=76,
            skipped_assessments=["valuation", "risk", "upside"],
        )
        assert len(result.skipped_assessments) == 3


class TestDraftRecommendation:
    def test_valid_draft(self):
        draft = DraftRecommendation(
            ticker="AAPL",
            action=Action.BUY,
            conviction_score=78,
            suggested_allocation_gbp=3.50,
            quantity=0.0201,
            holding_period_months=18,
        )
        assert draft.action == Action.BUY
        assert draft.quantity == 0.0201


class TestRecommendation:
    def test_valid_recommendation(self):
        rec = Recommendation(
            recommendation_id="01HX123",
            user_id="user1",
            ticker="AAPL",
            action=Action.BUY,
            conviction_score=78,
            suggested_allocation_gbp=3.50,
            quantity=0.0201,
            holding_period_months=18,
            thesis="Strong revenue growth with expanding margins.",
            risks=["Valuation above sector median", "China revenue exposure"],
        )
        assert rec.status == RecommendationStatus.PENDING
        assert rec.order_status == OrderStatus.NOT_SUBMITTED
        assert len(rec.risks) == 2

    def test_thesis_max_length(self):
        with pytest.raises(ValidationError):
            Recommendation(
                recommendation_id="01HX123",
                user_id="user1",
                ticker="AAPL",
                action=Action.BUY,
                conviction_score=78,
                suggested_allocation_gbp=3.50,
                quantity=0.0201,
                holding_period_months=18,
                thesis="x" * 501,
                risks=["Risk 1"],
            )


class TestPortfolio:
    def test_valid_portfolio(self):
        pos = Position(
            ticker="VWRL.L",
            quantity=0.0512,
            average_cost=4.85,
            current_price=95.20,
            current_value=4.87,
            unrealised_pnl=0.02,
        )
        portfolio = Portfolio(
            user_id="user1",
            positions=[pos],
            available_cash=5.25,
            total_value=10.12,
        )
        assert len(portfolio.positions) == 1
        assert portfolio.available_cash == 5.25

    def test_empty_portfolio(self):
        portfolio = Portfolio(
            user_id="user1",
            available_cash=10.0,
            total_value=10.0,
        )
        assert portfolio.positions == []


class TestOrder:
    def test_buy_order(self):
        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=0.0201,
            idempotency_key="key-123",
        )
        assert order.strategy == "QUANTITY"
        assert order.currency == "GBP"
        assert order.time_validity == TimeValidity.GOOD_TILL_CANCEL

    def test_sell_order_negative_quantity(self):
        order = Order(
            trading212_ticker="VWRL_EQ",
            side=OrderSide.SELL,
            quantity=-0.05,
            idempotency_key="key-456",
        )
        assert order.quantity == -0.05


class TestOrderResult:
    def test_successful_order(self):
        result = OrderResult(
            order_id="ord-123",
            status="filled",
            fill_price=185.52,
            filled_quantity=0.0201,
        )
        assert result.fill_price == 185.52

    def test_failed_order(self):
        result = OrderResult(
            status="failed",
            error_message="Insufficient funds",
        )
        assert result.order_id is None
        assert result.error_message == "Insufficient funds"


class TestPaperTrade:
    def test_open_paper_trade(self):
        trade = PaperTrade(
            trade_id="01HX456",
            user_id="user1",
            recommendation_id="01HX123",
            ticker="AAPL",
            entry_price=185.50,
            quantity=0.0201,
            entry_date=datetime(2024, 1, 15, 8, 30),
            current_price=190.00,
            unrealised_pnl=0.09,
        )
        assert trade.status == PaperTradeStatus.OPEN
        assert trade.exit_price is None


class TestRiskResult:
    def test_approved(self):
        result = RiskResult(
            approved=True,
            ticker="AAPL",
            recommendation_value_gbp=3.50,
            portfolio_value_gbp=10.00,
        )
        assert result.violations == []

    def test_rejected_with_violations(self):
        violation = RiskViolation(
            rule="max_position_pct",
            description="Position exceeds 50% of account value",
            computed_value=60.0,
            threshold=50.0,
        )
        result = RiskResult(
            approved=False,
            violations=[violation],
            ticker="AAPL",
            recommendation_value_gbp=6.00,
            portfolio_value_gbp=10.00,
        )
        assert not result.approved
        assert len(result.violations) == 1
        assert result.violations[0].rule == "max_position_pct"
