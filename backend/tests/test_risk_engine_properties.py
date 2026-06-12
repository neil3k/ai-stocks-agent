"""Property-based tests for the DefaultRiskEngine position sizing rules.

# Feature: ai-stock-trading-agent, Property 4: Risk engine enforces all position sizing rules

Uses Hypothesis to verify that the DefaultRiskEngine correctly enforces
all position sizing rules for any valid combination of portfolio state
and draft recommendation inputs.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.7**
"""

from hypothesis import given, settings, assume
from hypothesis import strategies as st

from src.models.portfolio import Portfolio, Position
from src.models.recommendation import Action, DraftRecommendation
from src.models.risk import RiskResult
from src.services.risk import DefaultRiskEngine


# --- Hypothesis Strategies ---

# Positive portfolio total values
portfolio_total_value = st.floats(
    min_value=1.0, max_value=1_000_000.0, allow_nan=False, allow_infinity=False
)

# Ticker symbols for generating positions
ticker_strategy = st.sampled_from(["AAPL", "MSFT", "GOOG", "TSLA", "AMZN", "META", "NVDA", "NFLX"])

# Unique ticker for the recommendation that is NOT in the above list
new_ticker_strategy = st.sampled_from(["BABA", "JPM", "V", "JNJ", "WMT", "PG"])


@st.composite
def portfolio_with_positions(draw, num_positions: int, total_value_strat=portfolio_total_value):
    """Generate a portfolio with a specific number of distinct positions."""
    total_value = draw(total_value_strat)
    tickers = draw(
        st.lists(
            ticker_strategy,
            min_size=num_positions,
            max_size=num_positions,
            unique=True,
        )
    )

    # Distribute value: some in positions, rest in cash
    # Each position gets a small fraction so cash stays reasonable
    position_fraction = draw(
        st.floats(min_value=0.05, max_value=0.6, allow_nan=False, allow_infinity=False)
    )
    position_total = total_value * position_fraction
    per_position_value = position_total / num_positions if num_positions > 0 else 0.0
    available_cash = total_value - position_total

    positions = []
    for ticker in tickers:
        price = draw(st.floats(min_value=0.01, max_value=10000.0, allow_nan=False, allow_infinity=False))
        quantity = per_position_value / price if price > 0 else 0.0
        positions.append(
            Position(
                ticker=ticker,
                quantity=quantity,
                average_cost=price,
                current_price=price,
                current_value=per_position_value,
            )
        )

    return Portfolio(
        user_id="test-user",
        positions=positions,
        available_cash=available_cash,
        total_value=total_value,
    )


# --- Engine Instance ---

engine = DefaultRiskEngine(
    max_position_pct=50.0,
    cash_reserve_pct=10.0,
    max_positions=3,
    max_fee_ratio_pct=1.0,
)


# --- Property Tests ---


class TestMaxPositionPctRule:
    """Property: For ANY DraftRecommendation where suggested_allocation_gbp > 50%
    of portfolio.total_value, the result SHALL have approved=False and include
    a 'max_position_pct' violation.

    **Validates: Requirements 3.1**
    """

    @given(
        total_value=portfolio_total_value,
        excess_fraction=st.floats(
            min_value=0.001, max_value=1.0, allow_nan=False, allow_infinity=False
        ),
    )
    @settings(max_examples=200)
    def test_allocation_exceeding_50_pct_triggers_violation(
        self, total_value: float, excess_fraction: float
    ):
        """Allocation > 50% of portfolio total value must produce max_position_pct violation."""
        # Construct allocation that exceeds 50%
        allocation = total_value * 0.5 + (total_value * excess_fraction * 0.5)
        assume(allocation > total_value * 0.5)
        # Keep fees small to avoid confounding fee violation
        fees = 0.0

        portfolio = Portfolio(
            user_id="test-user",
            positions=[],
            available_cash=total_value,
            total_value=total_value,
        )

        rec = DraftRecommendation(
            ticker="TEST",
            action=Action.BUY,
            conviction_score=75,
            suggested_allocation_gbp=allocation,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=fees,
        )

        result = engine.validate(rec, portfolio)

        assert result.approved is False, (
            f"Expected rejected: allocation £{allocation:.2f} > 50% of £{total_value:.2f}"
        )
        violation_rules = [v.rule for v in result.violations]
        assert "max_position_pct" in violation_rules, (
            f"Expected 'max_position_pct' violation for allocation "
            f"£{allocation:.2f} vs portfolio £{total_value:.2f}"
        )


class TestCashReservePctRule:
    """Property: For ANY DraftRecommendation where (available_cash - allocation - fees)
    < 10% of total_value, the result SHALL have approved=False and include
    a 'cash_reserve_pct' violation.

    **Validates: Requirements 3.2**
    """

    @given(
        total_value=st.floats(
            min_value=100.0, max_value=1_000_000.0, allow_nan=False, allow_infinity=False
        ),
        cash_fraction=st.floats(
            min_value=0.11, max_value=0.50, allow_nan=False, allow_infinity=False
        ),
        shortfall_fraction=st.floats(
            min_value=0.001, max_value=0.5, allow_nan=False, allow_infinity=False
        ),
    )
    @settings(max_examples=200)
    def test_purchase_leaving_insufficient_cash_triggers_violation(
        self, total_value: float, cash_fraction: float, shortfall_fraction: float
    ):
        """Purchase cost that leaves cash below 10% reserve must produce cash_reserve_pct violation."""
        available_cash = total_value * cash_fraction
        min_required_cash = total_value * 0.10

        # Create an allocation + fees that leaves less than required
        # remaining = available_cash - allocation - fees < min_required_cash
        # so: allocation + fees > available_cash - min_required_cash
        max_spend = available_cash - min_required_cash
        overspend = max_spend * shortfall_fraction
        total_cost = max_spend + overspend

        # Split into allocation and small fees
        allocation = total_cost * 0.95
        fees = total_cost * 0.05

        # Keep allocation <= 50% to avoid max_position_pct confounding
        assume(allocation <= total_value * 0.5)
        assume(allocation > 0)

        remaining_cash = available_cash - allocation - fees
        assume(remaining_cash < min_required_cash)

        portfolio = Portfolio(
            user_id="test-user",
            positions=[],
            available_cash=available_cash,
            total_value=total_value,
        )

        rec = DraftRecommendation(
            ticker="TEST",
            action=Action.BUY,
            conviction_score=75,
            suggested_allocation_gbp=allocation,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=fees,
        )

        result = engine.validate(rec, portfolio)

        assert result.approved is False, (
            f"Expected rejected: remaining cash £{remaining_cash:.2f} < "
            f"10% of £{total_value:.2f} = £{min_required_cash:.2f}"
        )
        violation_rules = [v.rule for v in result.violations]
        assert "cash_reserve_pct" in violation_rules, (
            f"Expected 'cash_reserve_pct' violation. Remaining cash "
            f"£{remaining_cash:.2f} < required £{min_required_cash:.2f}"
        )


class TestMaxPositionsRule:
    """Property: For ANY portfolio with 3 distinct positions and a DraftRecommendation
    for a NEW ticker, the result SHALL have approved=False and include a
    'max_positions' violation.

    **Validates: Requirements 3.3**
    """

    @given(
        portfolio=portfolio_with_positions(num_positions=3),
        new_ticker=new_ticker_strategy,
    )
    @settings(max_examples=200)
    def test_new_ticker_with_3_existing_positions_triggers_violation(
        self, portfolio: Portfolio, new_ticker: str
    ):
        """Adding a 4th distinct ticker must produce max_positions violation."""
        # Ensure the new ticker is NOT already in the portfolio
        existing_tickers = {pos.ticker for pos in portfolio.positions}
        assume(new_ticker not in existing_tickers)

        # Use a small allocation to avoid triggering other rules
        small_allocation = portfolio.total_value * 0.05
        assume(small_allocation > 0)

        rec = DraftRecommendation(
            ticker=new_ticker,
            action=Action.BUY,
            conviction_score=75,
            suggested_allocation_gbp=small_allocation,
            quantity=0.01,
            holding_period_months=12,
            estimated_fees=0.0,
        )

        result = engine.validate(rec, portfolio)

        assert result.approved is False, (
            f"Expected rejected: adding {new_ticker} to portfolio with "
            f"{len(existing_tickers)} existing positions"
        )
        violation_rules = [v.rule for v in result.violations]
        assert "max_positions" in violation_rules, (
            f"Expected 'max_positions' violation when adding ticker "
            f"'{new_ticker}' to portfolio with 3 positions"
        )


class TestMaxFeeRatioPctRule:
    """Property: For ANY DraftRecommendation where (estimated_fees / suggested_allocation_gbp)
    > 1%, the result SHALL have approved=False and include a 'max_fee_ratio_pct' violation.

    **Validates: Requirements 3.4**
    """

    @given(
        total_value=st.floats(
            min_value=1000.0, max_value=1_000_000.0, allow_nan=False, allow_infinity=False
        ),
        allocation_fraction=st.floats(
            min_value=0.01, max_value=0.45, allow_nan=False, allow_infinity=False
        ),
        fee_ratio_pct=st.floats(
            min_value=1.01, max_value=50.0, allow_nan=False, allow_infinity=False
        ),
    )
    @settings(max_examples=200)
    def test_fee_ratio_exceeding_1_pct_triggers_violation(
        self, total_value: float, allocation_fraction: float, fee_ratio_pct: float
    ):
        """Fee ratio > 1% of position value must produce max_fee_ratio_pct violation."""
        allocation = total_value * allocation_fraction
        fees = allocation * (fee_ratio_pct / 100.0)

        assume(allocation > 0)
        assume(fees > 0)
        assume((fees / allocation) * 100 > 1.0)

        portfolio = Portfolio(
            user_id="test-user",
            positions=[],
            available_cash=total_value,
            total_value=total_value,
        )

        rec = DraftRecommendation(
            ticker="TEST",
            action=Action.BUY,
            conviction_score=75,
            suggested_allocation_gbp=allocation,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=fees,
        )

        result = engine.validate(rec, portfolio)

        assert result.approved is False, (
            f"Expected rejected: fee ratio {fee_ratio_pct:.2f}% > 1%"
        )
        violation_rules = [v.rule for v in result.violations]
        assert "max_fee_ratio_pct" in violation_rules, (
            f"Expected 'max_fee_ratio_pct' violation for fee ratio "
            f"{fee_ratio_pct:.2f}%"
        )


class TestMultipleViolationsEnumerated:
    """Property: When MULTIPLE rules are violated, ALL violations SHALL be
    enumerated (not just the first one) — verify len(violations) matches
    the expected count.

    **Validates: Requirements 3.7**
    """

    @given(
        total_value=st.floats(
            min_value=100.0, max_value=100_000.0, allow_nan=False, allow_infinity=False
        ),
    )
    @settings(max_examples=200)
    def test_all_four_violations_enumerated(self, total_value: float):
        """When all 4 rules are violated, result must contain exactly 4 violations."""
        # Construct a scenario that violates all 4 rules:
        # 1. max_position_pct: allocation > 50% of total_value
        # 2. cash_reserve_pct: remaining cash < 10% of total_value
        # 3. max_positions: 3 existing + new ticker
        # 4. max_fee_ratio_pct: fees > 1% of allocation

        allocation = total_value * 0.6  # 60% > 50% -> violates rule 1
        fees = allocation * 0.05  # 5% > 1% -> violates rule 4

        # Portfolio: 3 existing positions taking 40% value, only 60% cash
        # With allocation of 60% + fees of 3%, total spend = 63%
        # Remaining cash = 60% - 63% = -3% which is < 10% -> violates rule 2
        per_pos_value = total_value * 0.40 / 3.0
        available_cash = total_value * 0.60

        portfolio = Portfolio(
            user_id="test-user",
            positions=[
                Position(
                    ticker="A", quantity=1.0, average_cost=per_pos_value,
                    current_price=per_pos_value, current_value=per_pos_value,
                ),
                Position(
                    ticker="B", quantity=1.0, average_cost=per_pos_value,
                    current_price=per_pos_value, current_value=per_pos_value,
                ),
                Position(
                    ticker="C", quantity=1.0, average_cost=per_pos_value,
                    current_price=per_pos_value, current_value=per_pos_value,
                ),
            ],
            available_cash=available_cash,
            total_value=total_value,
        )

        rec = DraftRecommendation(
            ticker="NEW_TICKER",
            action=Action.BUY,
            conviction_score=75,
            suggested_allocation_gbp=allocation,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=fees,
        )

        result = engine.validate(rec, portfolio)

        assert result.approved is False

        violation_rules = {v.rule for v in result.violations}
        assert "max_position_pct" in violation_rules, "max_position_pct violation missing"
        assert "cash_reserve_pct" in violation_rules, "cash_reserve_pct violation missing"
        assert "max_positions" in violation_rules, "max_positions violation missing"
        assert "max_fee_ratio_pct" in violation_rules, "max_fee_ratio_pct violation missing"
        assert len(result.violations) == 4, (
            f"Expected 4 violations, got {len(result.violations)}: "
            f"{[v.rule for v in result.violations]}"
        )

    @given(
        total_value=st.floats(
            min_value=100.0, max_value=100_000.0, allow_nan=False, allow_infinity=False
        ),
        fee_ratio_pct=st.floats(
            min_value=1.5, max_value=20.0, allow_nan=False, allow_infinity=False
        ),
    )
    @settings(max_examples=200)
    def test_two_violations_both_reported(
        self, total_value: float, fee_ratio_pct: float
    ):
        """When exactly 2 rules are violated, both violations appear in results."""
        # Violate max_position_pct and max_fee_ratio_pct only
        # Keep positions < 3 and cash high enough to avoid cash_reserve violation
        allocation = total_value * 0.55  # > 50% -> rule 1 violated
        fees = allocation * (fee_ratio_pct / 100.0)  # > 1% -> rule 4 violated

        # Use large available_cash to avoid cash_reserve violation
        available_cash = total_value  # no positions, all cash

        # Ensure cash reserve is not violated: remaining = available_cash - allocation - fees
        # Must be >= 10% of total_value
        # available_cash = total_value, allocation = 0.55 * total_value, fees = small-ish
        remaining = available_cash - allocation - fees
        min_required = total_value * 0.10
        assume(remaining >= min_required)

        portfolio = Portfolio(
            user_id="test-user",
            positions=[],  # 0 positions, so max_positions won't trigger
            available_cash=available_cash,
            total_value=total_value,
        )

        rec = DraftRecommendation(
            ticker="TEST",
            action=Action.BUY,
            conviction_score=75,
            suggested_allocation_gbp=allocation,
            quantity=1.0,
            holding_period_months=12,
            estimated_fees=fees,
        )

        result = engine.validate(rec, portfolio)

        assert result.approved is False
        violation_rules = {v.rule for v in result.violations}
        assert "max_position_pct" in violation_rules, "max_position_pct should be violated"
        assert "max_fee_ratio_pct" in violation_rules, "max_fee_ratio_pct should be violated"
        assert len(result.violations) == 2, (
            f"Expected exactly 2 violations, got {len(result.violations)}: "
            f"{[v.rule for v in result.violations]}"
        )
