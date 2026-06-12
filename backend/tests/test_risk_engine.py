"""Unit tests for DefaultRiskEngine.

Tests cover:
- Each rule violation individually (max position, cash reserve, max positions, fee ratio)
- Multiple simultaneous violations
- Approved case (all rules pass)
- Edge cases (boundary values, zero portfolio, existing ticker)
"""

import logging

import pytest

from src.models.portfolio import Portfolio, Position
from src.models.recommendation import Action, DraftRecommendation
from src.models.risk import RiskResult, RiskViolation
from src.services.risk import DefaultRiskEngine


# --- Fixtures ---


@pytest.fixture
def engine() -> DefaultRiskEngine:
    """Create a DefaultRiskEngine with default thresholds."""
    return DefaultRiskEngine(
        max_position_pct=50.0,
        cash_reserve_pct=10.0,
        max_positions=3,
        max_fee_ratio_pct=1.0,
    )


@pytest.fixture
def base_portfolio() -> Portfolio:
    """A portfolio with £100 total value: £60 cash, 1 position worth £40."""
    return Portfolio(
        user_id="test-user",
        positions=[
            Position(
                ticker="VWRL.L",
                quantity=1.0,
                average_cost=38.0,
                current_price=40.0,
                current_value=40.0,
            )
        ],
        available_cash=60.0,
        total_value=100.0,
    )


@pytest.fixture
def draft_recommendation() -> DraftRecommendation:
    """A valid draft recommendation within all default limits."""
    return DraftRecommendation(
        ticker="AAPL",
        action=Action.BUY,
        conviction_score=75,
        suggested_allocation_gbp=20.0,
        quantity=0.1,
        holding_period_months=12,
        estimated_fees=0.10,
    )


# --- Approved Case Tests ---


class TestApprovedCase:
    """Tests where the recommendation passes all risk rules."""

    def test_recommendation_within_all_limits_is_approved(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio, draft_recommendation: DraftRecommendation
    ):
        """A recommendation that satisfies all rules should be approved."""
        result = engine.validate(draft_recommendation, base_portfolio)

        assert result.approved is True
        assert result.violations == []
        assert result.ticker == "AAPL"
        assert result.recommendation_value_gbp == 20.0
        assert result.portfolio_value_gbp == 100.0

    def test_position_at_exactly_50_pct_is_approved(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Position value at exactly 50% boundary should be approved."""
        rec = DraftRecommendation(
            ticker="MSFT",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=50.0,  # Exactly 50% of £100
            quantity=0.5,
            holding_period_months=12,
            estimated_fees=0.0,
        )
        result = engine.validate(rec, base_portfolio)
        assert result.approved is True

    def test_buying_existing_ticker_does_not_increase_position_count(
        self, engine: DefaultRiskEngine
    ):
        """Adding to an existing position should not count as a new position."""
        portfolio = Portfolio(
            user_id="test-user",
            positions=[
                Position(ticker="AAPL", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
                Position(ticker="MSFT", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
                Position(ticker="GOOG", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
            ],
            available_cash=70.0,
            total_value=100.0,
        )
        # Buying more AAPL (already held) should not trigger max_positions
        rec = DraftRecommendation(
            ticker="AAPL",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=10.0,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=0.05,
        )
        result = engine.validate(rec, portfolio)
        assert result.approved is True

    def test_fee_at_exactly_1_pct_is_approved(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Fee ratio at exactly 1% boundary should be approved."""
        rec = DraftRecommendation(
            ticker="MSFT",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=10.0,
            quantity=0.1,
            holding_period_months=12,
            estimated_fees=0.10,  # Exactly 1% of £10
        )
        result = engine.validate(rec, base_portfolio)
        assert result.approved is True


# --- Max Position Violation Tests ---


class TestMaxPositionViolation:
    """Tests for the max position size rule (50% of account)."""

    def test_position_exceeding_50_pct_is_rejected(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Position value > 50% of total account should trigger violation."""
        rec = DraftRecommendation(
            ticker="TSLA",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=51.0,  # 51% of £100
            quantity=0.5,
            holding_period_months=12,
            estimated_fees=0.0,
        )
        result = engine.validate(rec, base_portfolio)

        assert result.approved is False
        assert len(result.violations) >= 1
        position_violation = next(
            v for v in result.violations if v.rule == "max_position_pct"
        )
        assert position_violation.computed_value == pytest.approx(51.0, rel=0.01)
        assert position_violation.threshold == 50.0

    def test_position_large_fraction_of_account(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Position worth 90% of account should be rejected."""
        rec = DraftRecommendation(
            ticker="TSLA",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=90.0,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=0.0,
        )
        result = engine.validate(rec, base_portfolio)

        assert result.approved is False
        violations_by_rule = {v.rule for v in result.violations}
        assert "max_position_pct" in violations_by_rule


# --- Cash Reserve Violation Tests ---


class TestCashReserveViolation:
    """Tests for the cash reserve rule (10% of account after purchase)."""

    def test_purchase_leaving_less_than_10_pct_cash_is_rejected(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Purchase that leaves cash < 10% of total account should fail."""
        # Portfolio: £60 cash, £100 total. 10% reserve = £10.
        # Buy £52 -> remaining = £60 - £52 = £8 < £10
        rec = DraftRecommendation(
            ticker="MSFT",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=50.0,
            quantity=0.5,
            holding_period_months=12,
            estimated_fees=2.0,  # Total cost: £52
        )
        result = engine.validate(rec, base_portfolio)

        assert result.approved is False
        cash_violation = next(
            v for v in result.violations if v.rule == "cash_reserve_pct"
        )
        assert cash_violation.threshold == 10.0
        # Remaining cash = £60 - £52 = £8, which is 8% of £100
        assert cash_violation.computed_value == pytest.approx(8.0, rel=0.01)

    def test_purchase_leaving_exactly_10_pct_cash_is_approved(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Purchase that leaves cash at exactly 10% should be approved."""
        # Portfolio: £60 cash, £100 total. 10% = £10.
        # Buy £50 -> remaining = £60 - £50 = £10 (exactly 10%)
        rec = DraftRecommendation(
            ticker="MSFT",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=49.5,
            quantity=0.5,
            holding_period_months=12,
            estimated_fees=0.5,  # Total cost: £50
        )
        result = engine.validate(rec, base_portfolio)

        # No cash reserve violation
        cash_violations = [v for v in result.violations if v.rule == "cash_reserve_pct"]
        assert len(cash_violations) == 0

    def test_fees_count_toward_cash_deduction(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Fees are included when calculating remaining cash."""
        # Portfolio: £60 cash, £100 total.
        # Buy £45 + £6 fees = £51 total cost -> remaining = £9 < £10
        rec = DraftRecommendation(
            ticker="MSFT",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=45.0,
            quantity=0.5,
            holding_period_months=12,
            estimated_fees=6.0,
        )
        result = engine.validate(rec, base_portfolio)

        cash_violations = [v for v in result.violations if v.rule == "cash_reserve_pct"]
        assert len(cash_violations) == 1


# --- Max Positions Violation Tests ---


class TestMaxPositionsViolation:
    """Tests for the max positions rule (3 distinct positions)."""

    def test_exceeding_3_positions_is_rejected(self, engine: DefaultRiskEngine):
        """Adding a 4th distinct position should trigger violation."""
        portfolio = Portfolio(
            user_id="test-user",
            positions=[
                Position(ticker="AAPL", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
                Position(ticker="MSFT", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
                Position(ticker="GOOG", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
            ],
            available_cash=70.0,
            total_value=100.0,
        )
        # Try to add a 4th distinct ticker
        rec = DraftRecommendation(
            ticker="TSLA",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=10.0,
            quantity=0.1,
            holding_period_months=12,
            estimated_fees=0.05,
        )
        result = engine.validate(rec, portfolio)

        assert result.approved is False
        pos_violation = next(
            v for v in result.violations if v.rule == "max_positions"
        )
        assert pos_violation.computed_value == 4.0
        assert pos_violation.threshold == 3.0

    def test_at_max_positions_with_new_ticker_rejected(self, engine: DefaultRiskEngine):
        """At exactly max positions, a new ticker is rejected."""
        portfolio = Portfolio(
            user_id="test-user",
            positions=[
                Position(ticker="A", quantity=1.0, average_cost=5.0, current_price=5.0, current_value=5.0),
                Position(ticker="B", quantity=1.0, average_cost=5.0, current_price=5.0, current_value=5.0),
                Position(ticker="C", quantity=1.0, average_cost=5.0, current_price=5.0, current_value=5.0),
            ],
            available_cash=85.0,
            total_value=100.0,
        )
        rec = DraftRecommendation(
            ticker="D",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=10.0,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=0.05,
        )
        result = engine.validate(rec, portfolio)

        pos_violations = [v for v in result.violations if v.rule == "max_positions"]
        assert len(pos_violations) == 1

    def test_below_max_positions_new_ticker_allowed(self, engine: DefaultRiskEngine):
        """Below max positions, a new ticker should pass."""
        portfolio = Portfolio(
            user_id="test-user",
            positions=[
                Position(ticker="A", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
                Position(ticker="B", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
            ],
            available_cash=80.0,
            total_value=100.0,
        )
        rec = DraftRecommendation(
            ticker="C",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=10.0,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=0.05,
        )
        result = engine.validate(rec, portfolio)

        pos_violations = [v for v in result.violations if v.rule == "max_positions"]
        assert len(pos_violations) == 0


# --- Fee Ratio Violation Tests ---


class TestFeeRatioViolation:
    """Tests for the fee ratio rule (max 1% of position value)."""

    def test_fee_exceeding_1_pct_is_rejected(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Fee > 1% of position value should trigger violation."""
        rec = DraftRecommendation(
            ticker="MSFT",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=10.0,
            quantity=0.1,
            holding_period_months=12,
            estimated_fees=0.15,  # 1.5% of £10
        )
        result = engine.validate(rec, base_portfolio)

        assert result.approved is False
        fee_violation = next(
            v for v in result.violations if v.rule == "max_fee_ratio_pct"
        )
        assert fee_violation.computed_value == pytest.approx(1.5, rel=0.01)
        assert fee_violation.threshold == 1.0

    def test_high_fee_ratio_on_small_position(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Small position with relatively high fee triggers violation."""
        rec = DraftRecommendation(
            ticker="MSFT",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=1.0,
            quantity=0.01,
            holding_period_months=12,
            estimated_fees=0.05,  # 5% of £1 position
        )
        result = engine.validate(rec, base_portfolio)

        fee_violations = [v for v in result.violations if v.rule == "max_fee_ratio_pct"]
        assert len(fee_violations) == 1
        assert fee_violations[0].computed_value == pytest.approx(5.0, rel=0.01)

    def test_zero_fee_is_approved(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Zero fees should always pass the fee ratio check."""
        rec = DraftRecommendation(
            ticker="MSFT",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=20.0,
            quantity=0.2,
            holding_period_months=12,
            estimated_fees=0.0,
        )
        result = engine.validate(rec, base_portfolio)

        fee_violations = [v for v in result.violations if v.rule == "max_fee_ratio_pct"]
        assert len(fee_violations) == 0


# --- Multiple Violations Tests ---


class TestMultipleViolations:
    """Tests where multiple rules are violated simultaneously."""

    def test_all_four_rules_violated_simultaneously(self, engine: DefaultRiskEngine):
        """A recommendation can violate all rules at once."""
        portfolio = Portfolio(
            user_id="test-user",
            positions=[
                Position(ticker="A", quantity=1.0, average_cost=5.0, current_price=5.0, current_value=5.0),
                Position(ticker="B", quantity=1.0, average_cost=5.0, current_price=5.0, current_value=5.0),
                Position(ticker="C", quantity=1.0, average_cost=5.0, current_price=5.0, current_value=5.0),
            ],
            available_cash=20.0,
            total_value=35.0,
        )
        # Position value £30 > 50% of £35 = £17.5 -> max_position_pct violated
        # Remaining cash: £20 - £30 - £5 = -£15 < 10% of £35 = £3.5 -> cash_reserve violated
        # New ticker "D" -> 4 positions > 3 -> max_positions violated
        # Fee £5 on £30 = 16.67% > 1% -> max_fee_ratio violated
        rec = DraftRecommendation(
            ticker="D",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=30.0,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=5.0,
        )
        result = engine.validate(rec, portfolio)

        assert result.approved is False
        violated_rules = {v.rule for v in result.violations}
        assert violated_rules == {
            "max_position_pct",
            "cash_reserve_pct",
            "max_positions",
            "max_fee_ratio_pct",
        }

    def test_two_rules_violated(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio
    ):
        """Position size and fee ratio violated together."""
        # Position £55 > 50% of £100, fee £2 on £55 = 3.6%
        rec = DraftRecommendation(
            ticker="MSFT",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=55.0,
            quantity=0.5,
            holding_period_months=12,
            estimated_fees=2.0,
        )
        result = engine.validate(rec, base_portfolio)

        assert result.approved is False
        violated_rules = {v.rule for v in result.violations}
        assert "max_position_pct" in violated_rules
        assert "max_fee_ratio_pct" in violated_rules

    def test_violations_enumerate_all_details(self, engine: DefaultRiskEngine):
        """Each violation contains meaningful computed_value and threshold."""
        portfolio = Portfolio(
            user_id="test-user",
            positions=[
                Position(ticker="A", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
                Position(ticker="B", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
                Position(ticker="C", quantity=1.0, average_cost=10.0, current_price=10.0, current_value=10.0),
            ],
            available_cash=70.0,
            total_value=100.0,
        )
        rec = DraftRecommendation(
            ticker="NEW",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=60.0,  # > 50%
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=2.0,  # 3.33% > 1%
        )
        result = engine.validate(rec, portfolio)

        # Should have violations for max_position_pct, max_positions, and max_fee_ratio_pct
        assert result.approved is False
        for violation in result.violations:
            assert violation.rule != ""
            assert violation.description != ""
            assert violation.threshold > 0


# --- Logging Tests ---


class TestLogging:
    """Tests that violations are logged correctly."""

    def test_rejection_logs_warning(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio, caplog
    ):
        """Rejected recommendation logs a warning with violation details."""
        rec = DraftRecommendation(
            ticker="TSLA",
            action=Action.BUY,
            conviction_score=70,
            suggested_allocation_gbp=55.0,
            quantity=0.5,
            holding_period_months=12,
            estimated_fees=0.0,
        )
        with caplog.at_level(logging.WARNING, logger="src.services.risk"):
            engine.validate(rec, base_portfolio)

        assert len(caplog.records) == 1
        assert "TSLA" in caplog.records[0].message
        assert "max_position_pct" in caplog.records[0].message

    def test_approved_recommendation_does_not_log(
        self, engine: DefaultRiskEngine, base_portfolio: Portfolio, draft_recommendation: DraftRecommendation, caplog
    ):
        """Approved recommendation should not produce any warning logs."""
        with caplog.at_level(logging.WARNING, logger="src.services.risk"):
            engine.validate(draft_recommendation, base_portfolio)

        assert len(caplog.records) == 0


# --- Edge Case Tests ---


class TestEdgeCases:
    """Edge cases and boundary conditions."""

    def test_empty_portfolio_no_positions(self, engine: DefaultRiskEngine):
        """Portfolio with no positions and some cash works correctly."""
        portfolio = Portfolio(
            user_id="test-user",
            positions=[],
            available_cash=100.0,
            total_value=100.0,
        )
        rec = DraftRecommendation(
            ticker="AAPL",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=30.0,
            quantity=0.2,
            holding_period_months=12,
            estimated_fees=0.10,
        )
        result = engine.validate(rec, portfolio)
        assert result.approved is True

    def test_zero_total_value_portfolio(self, engine: DefaultRiskEngine):
        """Portfolio with zero total value and a buy triggers max_position violation."""
        portfolio = Portfolio(
            user_id="test-user",
            positions=[],
            available_cash=0.0,
            total_value=0.0,
        )
        rec = DraftRecommendation(
            ticker="AAPL",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=5.0,
            quantity=0.1,
            holding_period_months=12,
            estimated_fees=0.01,
        )
        result = engine.validate(rec, portfolio)
        assert result.approved is False

    def test_custom_thresholds(self):
        """Engine respects custom threshold configuration."""
        engine = DefaultRiskEngine(
            max_position_pct=30.0,
            cash_reserve_pct=20.0,
            max_positions=2,
            max_fee_ratio_pct=0.5,
        )
        portfolio = Portfolio(
            user_id="test-user",
            positions=[
                Position(ticker="A", quantity=1.0, average_cost=20.0, current_price=20.0, current_value=20.0),
                Position(ticker="B", quantity=1.0, average_cost=20.0, current_price=20.0, current_value=20.0),
            ],
            available_cash=60.0,
            total_value=100.0,
        )
        # Position £35 > 30% of £100 -> violated
        # New ticker "C" -> 3 positions > 2 -> violated
        # Fee £0.6 on £35 = 1.7% > 0.5% -> violated
        rec = DraftRecommendation(
            ticker="C",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=35.0,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=0.60,
        )
        result = engine.validate(rec, portfolio)

        assert result.approved is False
        violated_rules = {v.rule for v in result.violations}
        assert "max_position_pct" in violated_rules
        assert "max_positions" in violated_rules
        assert "max_fee_ratio_pct" in violated_rules

    def test_zero_position_value_skips_fee_check(self, engine: DefaultRiskEngine):
        """Zero allocation should not trigger fee ratio violation."""
        portfolio = Portfolio(
            user_id="test-user",
            positions=[],
            available_cash=100.0,
            total_value=100.0,
        )
        rec = DraftRecommendation(
            ticker="AAPL",
            action=Action.BUY,
            conviction_score=80,
            suggested_allocation_gbp=0.0,
            quantity=0.0,
            holding_period_months=12,
            estimated_fees=0.0,
        )
        result = engine.validate(rec, portfolio)

        fee_violations = [v for v in result.violations if v.rule == "max_fee_ratio_pct"]
        assert len(fee_violations) == 0
