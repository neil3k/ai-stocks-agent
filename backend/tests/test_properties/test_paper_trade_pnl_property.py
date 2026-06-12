"""Property-based tests for paper trade P&L calculation correctness.

# Feature: ai-stock-trading-agent, Property 8: Paper trade P&L calculation correctness

**Validates: Requirements 6.3, 6.4**

Property 8: Paper trade P&L calculation correctness
- For ANY paper trade with entry price E, current price C, and quantity Q,
  the unrealised P&L SHALL equal (C - E) × Q.
- For ANY closed paper trade, the realised P&L SHALL equal
  (exit_price - entry_price) × quantity.
- The total return across closed trades SHALL equal the sum of individual
  realised P&L values.
- The win rate SHALL equal count(realised_pnl > 0) / count(closed_trades) * 100.
"""

import pytest
from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st

from src.services.performance_tracker import PerformanceTracker


# --- Hypothesis Strategies ---

# Prices: positive floats representing GBP stock prices
price_st = st.floats(
    min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False
)

# Entry price can be 0 (e.g. bonus shares) or positive
entry_price_st = st.floats(
    min_value=0.0, max_value=100000.0, allow_nan=False, allow_infinity=False
)

# Quantity: positive float representing shares (fractional allowed)
quantity_st = st.floats(
    min_value=0.0001, max_value=10000.0, allow_nan=False, allow_infinity=False
)

# Number of trades to simulate for summary tests
num_trades_st = st.integers(min_value=1, max_value=20)


@st.composite
def trade_params_st(draw):
    """Generate valid trade parameters: entry_price, current_price, quantity."""
    entry_price = draw(entry_price_st)
    current_price = draw(price_st)
    quantity = draw(quantity_st)
    return entry_price, current_price, quantity


@st.composite
def closed_trade_params_st(draw):
    """Generate valid parameters for a closed trade: entry_price, exit_price, quantity."""
    entry_price = draw(entry_price_st)
    exit_price = draw(price_st)
    quantity = draw(quantity_st)
    return entry_price, exit_price, quantity


@st.composite
def multiple_closed_trades_st(draw):
    """Generate a list of closed trade parameters for summary testing."""
    n = draw(st.integers(min_value=1, max_value=15))
    trades = []
    for _ in range(n):
        entry_price = draw(entry_price_st)
        exit_price = draw(price_st)
        quantity = draw(quantity_st)
        trades.append((entry_price, exit_price, quantity))
    return trades


# --- Property Tests ---


class TestPaperTradePnLCalculation:
    """Property 8: Paper trade P&L calculation correctness.

    **Validates: Requirements 6.3, 6.4**
    """

    @given(params=trade_params_st())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_unrealised_pnl_equals_current_minus_entry_times_quantity(
        self, params: tuple[float, float, float]
    ):
        """For ANY paper trade with entry price E, current price C, and quantity Q,
        unrealised_pnl SHALL always equal (C - E) × Q.

        **Validates: Requirements 6.3**
        """
        entry_price, current_price, quantity = params

        tracker = PerformanceTracker(user_id="test_user")
        trade = tracker.create_paper_trade(
            recommendation_id="rec_001",
            ticker="AAPL",
            entry_price=entry_price,
            quantity=quantity,
        )

        # Update price to current_price
        updated_trade = tracker.update_trade_price(trade.trade_id, current_price)

        expected_pnl = (current_price - entry_price) * quantity
        assert abs(updated_trade.unrealised_pnl - expected_pnl) < 1e-6, (
            f"Unrealised P&L should be ({current_price} - {entry_price}) × {quantity} = "
            f"{expected_pnl}, but got {updated_trade.unrealised_pnl}"
        )

    @given(params=closed_trade_params_st())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_realised_pnl_on_close_equals_exit_minus_entry_times_quantity(
        self, params: tuple[float, float, float]
    ):
        """For ANY closed paper trade, realised_pnl SHALL equal
        (exit_price - entry_price) × quantity.

        **Validates: Requirements 6.3**
        """
        entry_price, exit_price, quantity = params

        tracker = PerformanceTracker(user_id="test_user")
        trade = tracker.create_paper_trade(
            recommendation_id="rec_001",
            ticker="AAPL",
            entry_price=entry_price,
            quantity=quantity,
        )

        closed_trade = tracker.close_paper_trade(trade.trade_id, exit_price)

        expected_pnl = (exit_price - entry_price) * quantity
        assert abs(closed_trade.realised_pnl - expected_pnl) < 1e-6, (
            f"Realised P&L should be ({exit_price} - {entry_price}) × {quantity} = "
            f"{expected_pnl}, but got {closed_trade.realised_pnl}"
        )

    @given(trades_params=multiple_closed_trades_st())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_total_return_equals_sum_of_realised_pnl(
        self, trades_params: list[tuple[float, float, float]]
    ):
        """For ANY set of closed trades, total_return SHALL equal the sum of all
        individual realised_pnl values.

        **Validates: Requirements 6.4**
        """
        tracker = PerformanceTracker(user_id="test_user")

        expected_total_return = 0.0
        for i, (entry_price, exit_price, quantity) in enumerate(trades_params):
            trade = tracker.create_paper_trade(
                recommendation_id=f"rec_{i:03d}",
                ticker="AAPL",
                entry_price=entry_price,
                quantity=quantity,
            )
            tracker.close_paper_trade(trade.trade_id, exit_price)
            expected_total_return += (exit_price - entry_price) * quantity

        summary = tracker.get_performance_summary()

        assert abs(summary.total_return - expected_total_return) < 1e-4, (
            f"Total return should be {expected_total_return}, "
            f"but got {summary.total_return}"
        )

    @given(trades_params=multiple_closed_trades_st())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_win_rate_equals_winning_trades_over_total_closed(
        self, trades_params: list[tuple[float, float, float]]
    ):
        """For ANY set of closed trades, win_rate SHALL equal
        count(realised_pnl > 0) / count(closed_trades) * 100.

        **Validates: Requirements 6.4**
        """
        tracker = PerformanceTracker(user_id="test_user")

        winning_count = 0
        total_count = len(trades_params)

        for i, (entry_price, exit_price, quantity) in enumerate(trades_params):
            trade = tracker.create_paper_trade(
                recommendation_id=f"rec_{i:03d}",
                ticker="AAPL",
                entry_price=entry_price,
                quantity=quantity,
            )
            tracker.close_paper_trade(trade.trade_id, exit_price)
            realised_pnl = (exit_price - entry_price) * quantity
            if realised_pnl > 0:
                winning_count += 1

        expected_win_rate = (winning_count / total_count) * 100.0
        summary = tracker.get_performance_summary()

        assert abs(summary.win_rate_pct - expected_win_rate) < 1e-6, (
            f"Win rate should be {expected_win_rate}% "
            f"({winning_count}/{total_count} winning), "
            f"but got {summary.win_rate_pct}%"
        )
