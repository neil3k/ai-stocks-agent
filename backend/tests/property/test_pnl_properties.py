# Feature: ai-stock-trading-agent, Property 8: Paper trade P&L calculation correctness
"""Property-based tests for paper trade P&L calculation correctness.

**Validates: Requirements 6.3, 6.4**

Property 8: Paper trade P&L calculation correctness
- For any paper trade with entry price E, current price C, and quantity Q,
  the unrealised P&L SHALL equal (C - E) × Q.
- The total return across closed trades SHALL equal the sum of individual
  realised P&L values.
"""

import math

from hypothesis import given, settings
from hypothesis import strategies as st

from src.services.performance_tracker import PerformanceTracker


# --- Hypothesis Strategies ---

# Strategy for entry prices (positive, finite)
entry_price_st = st.floats(min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False)

# Strategy for current/exit prices (non-negative, finite)
price_st = st.floats(min_value=0.0, max_value=100000.0, allow_nan=False, allow_infinity=False)

# Strategy for quantities (positive, finite)
quantity_st = st.floats(min_value=0.0001, max_value=100000.0, allow_nan=False, allow_infinity=False)

# Strategy for ticker symbols
ticker_st = st.from_regex(r"[A-Z]{1,5}(\.[A-Z])?", fullmatch=True)

# Strategy for recommendation IDs
recommendation_id_st = st.text(
    alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd")),
    min_size=5,
    max_size=20,
)


# --- Property Tests ---


class TestPnlCalculationProperties:
    """Property 8: Paper trade P&L calculation correctness.

    **Validates: Requirements 6.3, 6.4**
    """

    @given(
        entry_price=entry_price_st,
        current_price=price_st,
        quantity=quantity_st,
        ticker=ticker_st,
        recommendation_id=recommendation_id_st,
    )
    @settings(max_examples=100)
    def test_unrealised_pnl_equals_price_diff_times_quantity(
        self,
        entry_price: float,
        current_price: float,
        quantity: float,
        ticker: str,
        recommendation_id: str,
    ):
        """For any paper trade with entry price E, current price C, and quantity Q,
        the unrealised P&L SHALL equal (C - E) × Q.

        **Validates: Requirements 6.3**
        """
        tracker = PerformanceTracker(user_id="test-user")

        # Create a paper trade
        trade = tracker.create_paper_trade(
            recommendation_id=recommendation_id,
            ticker=ticker,
            entry_price=entry_price,
            quantity=quantity,
        )

        # Update with new price
        updated_trade = tracker.update_trade_price(trade.trade_id, current_price)

        # Verify unrealised P&L calculation
        expected_pnl = (current_price - entry_price) * quantity

        assert math.isclose(updated_trade.unrealised_pnl, expected_pnl, rel_tol=1e-9, abs_tol=1e-9), (
            f"Unrealised P&L should be (C - E) × Q = ({current_price} - {entry_price}) × {quantity} "
            f"= {expected_pnl}, got {updated_trade.unrealised_pnl}"
        )

    @given(
        trades_data=st.lists(
            st.tuples(
                entry_price_st,  # entry_price
                price_st,        # exit_price
                quantity_st,     # quantity
            ),
            min_size=1,
            max_size=10,
        ),
    )
    @settings(max_examples=100)
    def test_total_return_equals_sum_of_individual_realised_pnl(
        self,
        trades_data: list[tuple[float, float, float]],
    ):
        """The total return across closed trades SHALL equal the sum of
        individual realised P&L values.

        **Validates: Requirements 6.4**
        """
        tracker = PerformanceTracker(user_id="test-user", initial_investment=100000.0)

        # Create and close multiple trades
        expected_total_return = 0.0
        individual_pnls: list[float] = []

        for i, (entry_price, exit_price, quantity) in enumerate(trades_data):
            trade = tracker.create_paper_trade(
                recommendation_id=f"rec-{i}",
                ticker=f"TK{i}",
                entry_price=entry_price,
                quantity=quantity,
            )

            closed_trade = tracker.close_paper_trade(trade.trade_id, exit_price)

            # Track individual realised P&L
            individual_pnl = (exit_price - entry_price) * quantity
            individual_pnls.append(individual_pnl)
            expected_total_return += individual_pnl

            # Verify each closed trade's realised P&L is correct
            assert math.isclose(closed_trade.realised_pnl, individual_pnl, rel_tol=1e-9, abs_tol=1e-9), (
                f"Trade {i} realised P&L should be ({exit_price} - {entry_price}) × {quantity} "
                f"= {individual_pnl}, got {closed_trade.realised_pnl}"
            )

        # Get performance summary and verify total return
        summary = tracker.get_performance_summary()

        assert math.isclose(summary.total_return, expected_total_return, rel_tol=1e-9, abs_tol=1e-9), (
            f"Total return should equal sum of individual realised P&Ls. "
            f"Expected {expected_total_return} (sum of {individual_pnls}), got {summary.total_return}"
        )
