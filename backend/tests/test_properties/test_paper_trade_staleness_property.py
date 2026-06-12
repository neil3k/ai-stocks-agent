"""Property-based tests for paper trade staleness detection.

# Feature: ai-stock-trading-agent, Property 9: Paper trade staleness detection

**Validates: Requirements 6.5**

Property 9: Paper trade staleness detection
- For ANY open paper trade where last_price_update is more than 48 hours in the past,
  the trade SHALL be flagged as stale.
- For ANY open paper trade where last_price_update is within 48 hours,
  the trade SHALL NOT be flagged as stale.
- Closed trades are NEVER flagged as stale regardless of time delta.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st

from src.models.trading import PaperTrade, PaperTradeStatus
from src.services.performance_tracker import PerformanceTracker


# --- Hypothesis Strategies ---

# Strategy for time deltas in hours (0-100 range)
hours_delta_st = st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False)

# Strategy for time deltas strictly greater than 48 hours
stale_hours_delta_st = st.floats(
    min_value=48.001, max_value=100.0, allow_nan=False, allow_infinity=False
)

# Strategy for time deltas at or below 48 hours (not stale)
fresh_hours_delta_st = st.floats(
    min_value=0.0, max_value=48.0, allow_nan=False, allow_infinity=False
)

# Strategy for entry prices
entry_price_st = st.floats(min_value=0.01, max_value=10000.0, allow_nan=False, allow_infinity=False)

# Strategy for quantities
quantity_st = st.floats(min_value=0.0001, max_value=1000.0, allow_nan=False, allow_infinity=False)

# Strategy for ticker symbols
ticker_st = st.sampled_from([
    "AAPL", "MSFT", "GOOGL", "AMZN", "VWRL.L", "HSBA.L", "TSLA", "META",
])


def _create_tracker_with_trade(
    hours_since_update: float,
    status: PaperTradeStatus = PaperTradeStatus.OPEN,
    entry_price: float = 100.0,
    quantity: float = 1.0,
    ticker: str = "AAPL",
) -> tuple[PerformanceTracker, str]:
    """Create a PerformanceTracker with a single trade whose last_price_update
    is `hours_since_update` hours in the past.

    Returns the tracker and the trade_id.
    """
    tracker = PerformanceTracker(user_id="test_user")

    # Use a fixed "now" point for the mock
    fixed_now = datetime(2024, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    last_update = fixed_now - timedelta(hours=hours_since_update)

    # Create the trade with the tracker
    with patch("src.services.performance_tracker._utcnow", return_value=last_update):
        trade = tracker.create_paper_trade(
            recommendation_id="rec_001",
            ticker=ticker,
            entry_price=entry_price,
            quantity=quantity,
        )

    # If the trade should be closed, close it
    if status == PaperTradeStatus.CLOSED:
        with patch("src.services.performance_tracker._utcnow", return_value=last_update):
            tracker.close_paper_trade(trade.trade_id, exit_price=entry_price * 1.1)

    # Now mock _utcnow to return fixed_now for staleness checks
    return tracker, trade.trade_id, fixed_now


# --- Property Tests ---


class TestPaperTradeStalenessDetection:
    """Property 9: Paper trade staleness detection.

    **Validates: Requirements 6.5**
    """

    @given(
        hours_delta=stale_hours_delta_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_stale_trade_detected_beyond_48_hours(
        self,
        hours_delta: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """For ANY time delta > 48 hours since last_price_update, the trade SHALL
        be flagged as stale by get_stale_trades().

        **Validates: Requirements 6.5**
        """
        tracker, trade_id, fixed_now = _create_tracker_with_trade(
            hours_since_update=hours_delta,
            status=PaperTradeStatus.OPEN,
            entry_price=entry_price,
            quantity=quantity,
            ticker=ticker,
        )

        # Check get_stale_trades returns this trade
        with patch("src.services.performance_tracker._utcnow", return_value=fixed_now):
            stale_trades = tracker.get_stale_trades(threshold_hours=48)

        assert len(stale_trades) == 1, (
            f"Expected 1 stale trade for hours_delta={hours_delta} (> 48h), "
            f"but got {len(stale_trades)}"
        )
        assert stale_trades[0].trade_id == trade_id

    @given(
        hours_delta=stale_hours_delta_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_flag_stale_trades_marks_as_stale(
        self,
        hours_delta: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """For ANY time delta > 48 hours, flag_stale_trades() SHALL mark the trade
        with PaperTradeStatus.STALE.

        **Validates: Requirements 6.5**
        """
        tracker, trade_id, fixed_now = _create_tracker_with_trade(
            hours_since_update=hours_delta,
            status=PaperTradeStatus.OPEN,
            entry_price=entry_price,
            quantity=quantity,
            ticker=ticker,
        )

        # Flag stale trades
        with patch("src.services.performance_tracker._utcnow", return_value=fixed_now):
            flagged = tracker.flag_stale_trades()

        assert len(flagged) == 1, (
            f"Expected 1 flagged trade for hours_delta={hours_delta} (> 48h), "
            f"but got {len(flagged)}"
        )
        assert flagged[0].trade_id == trade_id
        assert flagged[0].status == PaperTradeStatus.STALE

        # Verify the trade in the tracker is now stale
        trade = tracker.get_trade(trade_id)
        assert trade.status == PaperTradeStatus.STALE

    @given(
        hours_delta=fresh_hours_delta_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_fresh_trade_not_flagged_within_48_hours(
        self,
        hours_delta: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """For ANY time delta <= 48 hours since last_price_update, the trade SHALL
        NOT be flagged as stale.

        **Validates: Requirements 6.5**
        """
        tracker, trade_id, fixed_now = _create_tracker_with_trade(
            hours_since_update=hours_delta,
            status=PaperTradeStatus.OPEN,
            entry_price=entry_price,
            quantity=quantity,
            ticker=ticker,
        )

        # Check get_stale_trades does NOT return this trade
        with patch("src.services.performance_tracker._utcnow", return_value=fixed_now):
            stale_trades = tracker.get_stale_trades(threshold_hours=48)

        assert len(stale_trades) == 0, (
            f"Expected 0 stale trades for hours_delta={hours_delta} (<= 48h), "
            f"but got {len(stale_trades)}"
        )

        # Also verify flag_stale_trades does not flag it
        with patch("src.services.performance_tracker._utcnow", return_value=fixed_now):
            flagged = tracker.flag_stale_trades()

        assert len(flagged) == 0, (
            f"Expected 0 flagged trades for hours_delta={hours_delta} (<= 48h), "
            f"but got {len(flagged)}"
        )

        # Trade should remain OPEN
        trade = tracker.get_trade(trade_id)
        assert trade.status == PaperTradeStatus.OPEN

    @given(
        hours_delta=hours_delta_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_closed_trades_never_flagged_as_stale(
        self,
        hours_delta: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """Closed trades are NEVER flagged as stale regardless of time delta.

        **Validates: Requirements 6.5**
        """
        tracker, trade_id, fixed_now = _create_tracker_with_trade(
            hours_since_update=hours_delta,
            status=PaperTradeStatus.CLOSED,
            entry_price=entry_price,
            quantity=quantity,
            ticker=ticker,
        )

        # get_stale_trades should not return closed trades
        with patch("src.services.performance_tracker._utcnow", return_value=fixed_now):
            stale_trades = tracker.get_stale_trades(threshold_hours=48)

        assert len(stale_trades) == 0, (
            f"Expected 0 stale trades for closed trade with hours_delta={hours_delta}, "
            f"but got {len(stale_trades)}"
        )

        # flag_stale_trades should not flag closed trades
        with patch("src.services.performance_tracker._utcnow", return_value=fixed_now):
            flagged = tracker.flag_stale_trades()

        assert len(flagged) == 0, (
            f"Expected 0 flagged trades for closed trade with hours_delta={hours_delta}, "
            f"but got {len(flagged)}"
        )

    @given(
        hours_delta=stale_hours_delta_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_stale_trades_appear_in_performance_summary(
        self,
        hours_delta: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """For ANY stale trade (> 48h without update), the performance summary
        SHALL include it in the stale_trades count.

        **Validates: Requirements 6.5**
        """
        tracker, trade_id, fixed_now = _create_tracker_with_trade(
            hours_since_update=hours_delta,
            status=PaperTradeStatus.OPEN,
            entry_price=entry_price,
            quantity=quantity,
            ticker=ticker,
        )

        # First flag the stale trades
        with patch("src.services.performance_tracker._utcnow", return_value=fixed_now):
            tracker.flag_stale_trades()

        # Then check the performance summary
        summary = tracker.get_performance_summary()
        assert summary.stale_trades == 1, (
            f"Expected stale_trades=1 in performance summary for "
            f"hours_delta={hours_delta} (> 48h), but got {summary.stale_trades}"
        )
        assert summary.open_trades == 0, (
            f"Stale trade should not be counted as open, "
            f"but got open_trades={summary.open_trades}"
        )
