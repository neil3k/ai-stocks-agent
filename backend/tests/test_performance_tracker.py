"""Unit tests for PerformanceTracker service."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from src.models.trading import PaperTrade, PaperTradeStatus
from src.services.performance_tracker import PerformanceTracker, PerformanceSummary


def _utcnow():
    return datetime.now(timezone.utc)


class TestCreatePaperTrade:
    """Tests for create_paper_trade method."""

    def test_create_basic_trade(self):
        tracker = PerformanceTracker(user_id="user1")
        trade = tracker.create_paper_trade(
            recommendation_id="rec_001",
            ticker="AAPL",
            entry_price=150.0,
            quantity=2.0,
        )

        assert isinstance(trade, PaperTrade)
        assert trade.user_id == "user1"
        assert trade.recommendation_id == "rec_001"
        assert trade.ticker == "AAPL"
        assert trade.entry_price == 150.0
        assert trade.quantity == 2.0
        assert trade.current_price == 150.0
        assert trade.unrealised_pnl == 0.0
        assert trade.status == PaperTradeStatus.OPEN
        assert trade.exit_price is None
        assert trade.exit_date is None
        assert trade.realised_pnl is None

    def test_create_trade_sets_entry_date(self):
        tracker = PerformanceTracker()
        before = _utcnow()
        trade = tracker.create_paper_trade("rec1", "MSFT", 300.0, 1.0)
        after = _utcnow()

        assert before <= trade.entry_date <= after

    def test_create_trade_sets_last_price_update(self):
        tracker = PerformanceTracker()
        before = _utcnow()
        trade = tracker.create_paper_trade("rec1", "VWRL.L", 95.0, 0.05)
        after = _utcnow()

        assert before <= trade.last_price_update <= after

    def test_create_trade_generates_unique_ids(self):
        tracker = PerformanceTracker()
        trade1 = tracker.create_paper_trade("rec1", "AAPL", 150.0, 1.0)
        trade2 = tracker.create_paper_trade("rec2", "MSFT", 300.0, 1.0)

        assert trade1.trade_id != trade2.trade_id

    def test_create_trade_with_zero_entry_price(self):
        """Entry price of 0 is valid (e.g., free shares)."""
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "FREE", 0.0, 1.0)
        assert trade.entry_price == 0.0

    def test_create_trade_negative_entry_price_raises(self):
        tracker = PerformanceTracker()
        with pytest.raises(ValueError, match="Entry price must be non-negative"):
            tracker.create_paper_trade("rec1", "AAPL", -10.0, 1.0)

    def test_create_trade_zero_quantity_raises(self):
        tracker = PerformanceTracker()
        with pytest.raises(ValueError, match="Quantity must be positive"):
            tracker.create_paper_trade("rec1", "AAPL", 100.0, 0.0)

    def test_create_trade_negative_quantity_raises(self):
        tracker = PerformanceTracker()
        with pytest.raises(ValueError, match="Quantity must be positive"):
            tracker.create_paper_trade("rec1", "AAPL", 100.0, -1.0)

    def test_create_trade_fractional_quantity(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "VWRL.L", 95.20, 0.0512)
        assert trade.quantity == 0.0512

    def test_create_trade_stored_and_retrievable(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 150.0, 2.0)
        retrieved = tracker.get_trade(trade.trade_id)
        assert retrieved is not None
        assert retrieved.trade_id == trade.trade_id


class TestUpdateTradePrice:
    """Tests for update_trade_price method."""

    def test_update_price_recalculates_unrealised_pnl(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 2.0)

        updated = tracker.update_trade_price(trade.trade_id, 120.0)

        assert updated.current_price == 120.0
        # (120 - 100) * 2 = 40
        assert updated.unrealised_pnl == pytest.approx(40.0)

    def test_update_price_negative_pnl(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 3.0)

        updated = tracker.update_trade_price(trade.trade_id, 80.0)

        assert updated.current_price == 80.0
        # (80 - 100) * 3 = -60
        assert updated.unrealised_pnl == pytest.approx(-60.0)

    def test_update_price_refreshes_last_price_update(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        original_update = trade.last_price_update

        # Small delay to ensure different timestamps
        updated = tracker.update_trade_price(trade.trade_id, 105.0)
        assert updated.last_price_update >= original_update

    def test_update_price_restores_stale_to_open(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        # Manually set trade to stale by manipulating internal state
        stale_trade = trade.model_copy(
            update={
                "status": PaperTradeStatus.STALE,
                "last_price_update": _utcnow() - timedelta(hours=72),
            }
        )
        tracker._trades[trade.trade_id] = stale_trade

        updated = tracker.update_trade_price(trade.trade_id, 110.0)
        assert updated.status == PaperTradeStatus.OPEN

    def test_update_price_on_closed_trade_raises(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        tracker.close_paper_trade(trade.trade_id, 120.0)

        with pytest.raises(ValueError, match="Cannot update price on closed trade"):
            tracker.update_trade_price(trade.trade_id, 130.0)

    def test_update_price_nonexistent_trade_raises(self):
        tracker = PerformanceTracker()
        with pytest.raises(ValueError, match="Trade not found"):
            tracker.update_trade_price("nonexistent_id", 100.0)

    def test_update_price_negative_price_raises(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        with pytest.raises(ValueError, match="Price must be non-negative"):
            tracker.update_trade_price(trade.trade_id, -5.0)

    def test_update_price_to_zero(self):
        """Zero price is valid (e.g., stock becomes worthless)."""
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 2.0)

        updated = tracker.update_trade_price(trade.trade_id, 0.0)
        assert updated.current_price == 0.0
        # (0 - 100) * 2 = -200
        assert updated.unrealised_pnl == pytest.approx(-200.0)


class TestClosePaperTrade:
    """Tests for close_paper_trade method."""

    def test_close_trade_calculates_realised_pnl(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 2.0)

        closed = tracker.close_paper_trade(trade.trade_id, 150.0)

        assert closed.status == PaperTradeStatus.CLOSED
        assert closed.exit_price == 150.0
        # (150 - 100) * 2 = 100
        assert closed.realised_pnl == pytest.approx(100.0)
        assert closed.unrealised_pnl == 0.0

    def test_close_trade_losing_trade(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 3.0)

        closed = tracker.close_paper_trade(trade.trade_id, 80.0)

        # (80 - 100) * 3 = -60
        assert closed.realised_pnl == pytest.approx(-60.0)

    def test_close_trade_sets_exit_date(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        before = _utcnow()
        closed = tracker.close_paper_trade(trade.trade_id, 110.0)
        after = _utcnow()

        assert closed.exit_date is not None
        assert before <= closed.exit_date <= after

    def test_close_trade_sets_current_price_to_exit(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        tracker.update_trade_price(trade.trade_id, 120.0)

        closed = tracker.close_paper_trade(trade.trade_id, 130.0)
        assert closed.current_price == 130.0

    def test_close_already_closed_trade_raises(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        tracker.close_paper_trade(trade.trade_id, 110.0)

        with pytest.raises(ValueError, match="Trade already closed"):
            tracker.close_paper_trade(trade.trade_id, 120.0)

    def test_close_nonexistent_trade_raises(self):
        tracker = PerformanceTracker()
        with pytest.raises(ValueError, match="Trade not found"):
            tracker.close_paper_trade("nonexistent", 100.0)

    def test_close_trade_negative_exit_price_raises(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        with pytest.raises(ValueError, match="Exit price must be non-negative"):
            tracker.close_paper_trade(trade.trade_id, -10.0)

    def test_close_trade_zero_exit_price(self):
        """Zero exit price is valid (stock became worthless)."""
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 50.0, 2.0)

        closed = tracker.close_paper_trade(trade.trade_id, 0.0)
        # (0 - 50) * 2 = -100
        assert closed.realised_pnl == pytest.approx(-100.0)

    def test_close_trade_breakeven(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        closed = tracker.close_paper_trade(trade.trade_id, 100.0)
        assert closed.realised_pnl == pytest.approx(0.0)

    def test_close_trade_alias(self):
        """close_trade is an alias for close_paper_trade."""
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        closed = tracker.close_trade(trade.trade_id, 110.0)
        assert closed.status == PaperTradeStatus.CLOSED
        assert closed.realised_pnl == pytest.approx(10.0)

    def test_close_stale_trade(self):
        """Can close a stale trade."""
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        # Make it stale
        stale_trade = trade.model_copy(
            update={
                "status": PaperTradeStatus.STALE,
                "last_price_update": _utcnow() - timedelta(hours=72),
            }
        )
        tracker._trades[trade.trade_id] = stale_trade

        closed = tracker.close_paper_trade(trade.trade_id, 120.0)
        assert closed.status == PaperTradeStatus.CLOSED
        assert closed.realised_pnl == pytest.approx(20.0)


class TestFlagStaleTrades:
    """Tests for flag_stale_trades method."""

    def test_no_stale_trades(self):
        tracker = PerformanceTracker()
        tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        flagged = tracker.flag_stale_trades()
        assert flagged == []

    def test_flags_trade_beyond_48_hours(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        # Set last_price_update to 49 hours ago
        old_time = _utcnow() - timedelta(hours=49)
        stale_trade = trade.model_copy(update={"last_price_update": old_time})
        tracker._trades[trade.trade_id] = stale_trade

        flagged = tracker.flag_stale_trades()
        assert len(flagged) == 1
        assert flagged[0].trade_id == trade.trade_id
        assert flagged[0].status == PaperTradeStatus.STALE

    def test_does_not_flag_recently_updated(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        # Set last_price_update to 47 hours ago (still within threshold)
        recent_time = _utcnow() - timedelta(hours=47)
        recent_trade = trade.model_copy(update={"last_price_update": recent_time})
        tracker._trades[trade.trade_id] = recent_trade

        flagged = tracker.flag_stale_trades()
        assert flagged == []

    def test_does_not_flag_closed_trades(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        # Close the trade first, then backdate the price update
        tracker.close_paper_trade(trade.trade_id, 120.0)
        closed_trade = tracker._trades[trade.trade_id]
        old_trade = closed_trade.model_copy(
            update={"last_price_update": _utcnow() - timedelta(hours=72)}
        )
        tracker._trades[trade.trade_id] = old_trade

        flagged = tracker.flag_stale_trades()
        assert flagged == []

    def test_flags_multiple_stale_trades(self):
        tracker = PerformanceTracker()
        trade1 = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        trade2 = tracker.create_paper_trade("rec2", "MSFT", 200.0, 1.0)
        tracker.create_paper_trade("rec3", "VWRL.L", 95.0, 1.0)  # stays fresh

        old_time = _utcnow() - timedelta(hours=50)
        tracker._trades[trade1.trade_id] = trade1.model_copy(
            update={"last_price_update": old_time}
        )
        tracker._trades[trade2.trade_id] = trade2.model_copy(
            update={"last_price_update": old_time}
        )

        flagged = tracker.flag_stale_trades()
        assert len(flagged) == 2


class TestGetStaleTrades:
    """Tests for get_stale_trades method."""

    def test_no_stale_trades_returns_empty(self):
        tracker = PerformanceTracker()
        tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        stale = tracker.get_stale_trades()
        assert stale == []

    def test_returns_trades_beyond_threshold(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        # Set last_price_update to 49 hours ago
        old_time = _utcnow() - timedelta(hours=49)
        tracker._trades[trade.trade_id] = trade.model_copy(
            update={"last_price_update": old_time}
        )

        stale = tracker.get_stale_trades()
        assert len(stale) == 1
        assert stale[0].trade_id == trade.trade_id

    def test_custom_threshold(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        # Set last_price_update to 25 hours ago
        old_time = _utcnow() - timedelta(hours=25)
        tracker._trades[trade.trade_id] = trade.model_copy(
            update={"last_price_update": old_time}
        )

        # Default 48h threshold: not stale
        assert len(tracker.get_stale_trades(threshold_hours=48)) == 0
        # Custom 24h threshold: stale
        assert len(tracker.get_stale_trades(threshold_hours=24)) == 1

    def test_excludes_closed_trades(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        tracker.close_paper_trade(trade.trade_id, 110.0)

        # Backdate the closed trade's last_price_update
        closed_trade = tracker._trades[trade.trade_id]
        tracker._trades[trade.trade_id] = closed_trade.model_copy(
            update={"last_price_update": _utcnow() - timedelta(hours=72)}
        )

        stale = tracker.get_stale_trades()
        assert stale == []

    def test_includes_already_stale_status_trades(self):
        """Trades already marked STALE should also be returned."""
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        old_time = _utcnow() - timedelta(hours=72)
        tracker._trades[trade.trade_id] = trade.model_copy(
            update={
                "status": PaperTradeStatus.STALE,
                "last_price_update": old_time,
            }
        )

        stale = tracker.get_stale_trades()
        assert len(stale) == 1


class TestGetPerformanceSummary:
    """Tests for get_performance_summary method."""

    def test_empty_tracker(self):
        tracker = PerformanceTracker()
        summary = tracker.get_performance_summary()

        assert summary.total_return == 0.0
        assert summary.total_return_pct == 0.0
        assert summary.win_rate_pct == 0.0
        assert summary.average_holding_days == 0.0
        assert summary.closed_trades == 0
        assert summary.open_trades == 0
        assert summary.stale_trades == 0

    def test_only_open_trades(self):
        tracker = PerformanceTracker()
        tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        tracker.create_paper_trade("rec2", "MSFT", 200.0, 1.0)

        summary = tracker.get_performance_summary()
        assert summary.open_trades == 2
        assert summary.closed_trades == 0
        assert summary.total_return == 0.0

    def test_total_return_from_closed_trades(self):
        tracker = PerformanceTracker(initial_investment=100.0)
        trade1 = tracker.create_paper_trade("rec1", "AAPL", 100.0, 2.0)
        trade2 = tracker.create_paper_trade("rec2", "MSFT", 50.0, 1.0)

        # Close trade1 at profit: (150 - 100) * 2 = 100
        tracker.close_paper_trade(trade1.trade_id, 150.0)
        # Close trade2 at loss: (40 - 50) * 1 = -10
        tracker.close_paper_trade(trade2.trade_id, 40.0)

        summary = tracker.get_performance_summary()
        assert summary.total_return == pytest.approx(90.0)  # 100 + (-10)
        # total_return_pct = 90 / 100 * 100 = 90%
        assert summary.total_return_pct == pytest.approx(90.0)

    def test_win_rate_all_winners(self):
        tracker = PerformanceTracker()
        t1 = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        t2 = tracker.create_paper_trade("rec2", "MSFT", 100.0, 1.0)

        tracker.close_paper_trade(t1.trade_id, 110.0)
        tracker.close_paper_trade(t2.trade_id, 120.0)

        summary = tracker.get_performance_summary()
        assert summary.win_rate_pct == pytest.approx(100.0)

    def test_win_rate_mixed(self):
        tracker = PerformanceTracker()
        t1 = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        t2 = tracker.create_paper_trade("rec2", "MSFT", 100.0, 1.0)
        t3 = tracker.create_paper_trade("rec3", "GOOG", 100.0, 1.0)

        tracker.close_paper_trade(t1.trade_id, 120.0)  # win
        tracker.close_paper_trade(t2.trade_id, 80.0)   # loss
        tracker.close_paper_trade(t3.trade_id, 110.0)  # win

        summary = tracker.get_performance_summary()
        # 2/3 = 66.67%
        assert summary.win_rate_pct == pytest.approx(200.0 / 3.0)

    def test_win_rate_breakeven_not_counted_as_win(self):
        """A trade with realised_pnl == 0 is NOT a win."""
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        tracker.close_paper_trade(trade.trade_id, 100.0)

        summary = tracker.get_performance_summary()
        assert summary.win_rate_pct == 0.0

    def test_average_holding_days(self):
        tracker = PerformanceTracker()

        # Create a trade and close it after some time
        with patch(
            "src.services.performance_tracker._utcnow",
            return_value=datetime(2024, 1, 1, tzinfo=timezone.utc),
        ):
            trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        with patch(
            "src.services.performance_tracker._utcnow",
            return_value=datetime(2024, 1, 11, tzinfo=timezone.utc),
        ):
            tracker.close_paper_trade(trade.trade_id, 110.0)

        summary = tracker.get_performance_summary()
        assert summary.average_holding_days == pytest.approx(10.0)

    def test_stale_trades_counted(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        # Make stale
        old_time = _utcnow() - timedelta(hours=50)
        tracker._trades[trade.trade_id] = trade.model_copy(
            update={
                "status": PaperTradeStatus.STALE,
                "last_price_update": old_time,
            }
        )

        summary = tracker.get_performance_summary()
        assert summary.stale_trades == 1
        assert summary.open_trades == 0

    def test_to_dict(self):
        tracker = PerformanceTracker()
        summary = tracker.get_performance_summary()
        result = summary.to_dict()

        assert isinstance(result, dict)
        assert "total_return" in result
        assert "total_return_pct" in result
        assert "win_rate_pct" in result
        assert "average_holding_days" in result
        assert "closed_trades" in result
        assert "open_trades" in result
        assert "stale_trades" in result

    def test_total_return_pct_with_default_investment(self):
        """total_return_pct uses the default initial_investment of £10."""
        tracker = PerformanceTracker()  # default initial_investment=10.0
        trade = tracker.create_paper_trade("rec1", "AAPL", 5.0, 1.0)
        tracker.close_paper_trade(trade.trade_id, 6.0)

        summary = tracker.get_performance_summary()
        # realised_pnl = (6 - 5) * 1 = 1.0
        # total_return_pct = 1.0 / 10.0 * 100 = 10.0%
        assert summary.total_return_pct == pytest.approx(10.0)

    def test_total_return_pct_zero_initial_investment(self):
        """Returns 0.0 when initial_investment is 0 to avoid division by zero."""
        tracker = PerformanceTracker(initial_investment=0.0)
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        tracker.close_paper_trade(trade.trade_id, 120.0)

        summary = tracker.get_performance_summary()
        assert summary.total_return_pct == 0.0


class TestGetOpenTrades:
    """Tests for get_open_trades method."""

    def test_empty_tracker(self):
        tracker = PerformanceTracker()
        assert tracker.get_open_trades() == []

    def test_returns_only_open(self):
        tracker = PerformanceTracker()
        t1 = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        t2 = tracker.create_paper_trade("rec2", "MSFT", 200.0, 1.0)
        tracker.close_paper_trade(t1.trade_id, 110.0)

        open_trades = tracker.get_open_trades()
        assert len(open_trades) == 1
        assert open_trades[0].trade_id == t2.trade_id


class TestGetTrade:
    """Tests for get_trade method."""

    def test_existing_trade(self):
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        result = tracker.get_trade(trade.trade_id)
        assert result is not None
        assert result.trade_id == trade.trade_id

    def test_nonexistent_trade(self):
        tracker = PerformanceTracker()
        assert tracker.get_trade("nonexistent") is None


class TestGetAllTrades:
    """Tests for get_all_trades method."""

    def test_empty_tracker(self):
        tracker = PerformanceTracker()
        assert tracker.get_all_trades() == []

    def test_returns_all_statuses(self):
        tracker = PerformanceTracker()
        t1 = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)
        t2 = tracker.create_paper_trade("rec2", "MSFT", 200.0, 1.0)
        tracker.close_paper_trade(t1.trade_id, 110.0)

        all_trades = tracker.get_all_trades()
        assert len(all_trades) == 2


class TestIntegration:
    """Integration tests for full trade lifecycle."""

    def test_full_trade_lifecycle(self):
        """Test the complete lifecycle: create -> update -> close -> summary."""
        tracker = PerformanceTracker(user_id="investor1")

        # Create a trade
        trade = tracker.create_paper_trade("rec1", "VWRL.L", 95.20, 0.0512)
        assert trade.status == PaperTradeStatus.OPEN
        assert trade.unrealised_pnl == 0.0

        # Price goes up
        updated = tracker.update_trade_price(trade.trade_id, 100.0)
        # (100 - 95.20) * 0.0512 = 0.24576
        assert updated.unrealised_pnl == pytest.approx((100.0 - 95.20) * 0.0512)

        # Close the trade
        closed = tracker.close_paper_trade(trade.trade_id, 100.0)
        # (100 - 95.20) * 0.0512 = 0.24576
        assert closed.realised_pnl == pytest.approx((100.0 - 95.20) * 0.0512)
        assert closed.unrealised_pnl == 0.0

        # Check summary
        summary = tracker.get_performance_summary()
        assert summary.closed_trades == 1
        assert summary.open_trades == 0
        assert summary.win_rate_pct == 100.0
        assert summary.total_return == pytest.approx((100.0 - 95.20) * 0.0512)

    def test_multiple_trades_mixed_outcomes(self):
        """Multiple trades with different outcomes."""
        tracker = PerformanceTracker()

        # Win: AAPL
        t1 = tracker.create_paper_trade("rec1", "AAPL", 150.0, 2.0)
        # Loss: MSFT
        t2 = tracker.create_paper_trade("rec2", "MSFT", 300.0, 1.0)
        # Still open: GOOG
        tracker.create_paper_trade("rec3", "GOOG", 2800.0, 0.5)

        tracker.close_paper_trade(t1.trade_id, 180.0)  # +60
        tracker.close_paper_trade(t2.trade_id, 250.0)  # -50

        summary = tracker.get_performance_summary()
        assert summary.closed_trades == 2
        assert summary.open_trades == 1
        assert summary.total_return == pytest.approx(10.0)  # 60 + (-50)
        assert summary.win_rate_pct == pytest.approx(50.0)  # 1/2

    def test_stale_detection_and_recovery(self):
        """Trade goes stale, then gets a price update and recovers."""
        tracker = PerformanceTracker()
        trade = tracker.create_paper_trade("rec1", "AAPL", 100.0, 1.0)

        # Simulate 49 hours without update
        old_time = _utcnow() - timedelta(hours=49)
        tracker._trades[trade.trade_id] = trade.model_copy(
            update={"last_price_update": old_time}
        )

        # Check it's stale
        stale = tracker.get_stale_trades()
        assert len(stale) == 1

        # Flag it
        tracker.flag_stale_trades()
        assert tracker._trades[trade.trade_id].status == PaperTradeStatus.STALE

        # Price update recovers it
        updated = tracker.update_trade_price(trade.trade_id, 110.0)
        assert updated.status == PaperTradeStatus.OPEN

        # No longer stale
        stale = tracker.get_stale_trades()
        assert len(stale) == 0
