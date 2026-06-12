# Feature: ai-stock-trading-agent, Property 9: Paper trade staleness detection
"""Property-based tests for paper trade staleness detection.

**Validates: Requirements 6.5**

Property 9: Paper trade staleness detection
- For any open paper trade, if the last_price_update timestamp is more than
  48 hours in the past, the trade SHALL be flagged as stale.
- Trades with last_price_update within 48 hours SHALL NOT be flagged as stale.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from hypothesis import given, settings
from hypothesis import strategies as st

from src.models.trading import PaperTrade, PaperTradeStatus
from src.services.performance_tracker import PerformanceTracker


# --- Hypothesis Strategies ---

# Strategy for hours beyond the 48-hour threshold (just over to well beyond)
hours_beyond_threshold_st = st.floats(
    min_value=48.001, max_value=720.0, allow_nan=False, allow_infinity=False
)

# Strategy for hours within the 48-hour threshold (fresh trades)
hours_within_threshold_st = st.floats(
    min_value=0.0, max_value=47.999, allow_nan=False, allow_infinity=False
)

# Strategy for valid entry prices
entry_price_st = st.floats(
    min_value=0.01, max_value=10000.0, allow_nan=False, allow_infinity=False
)

# Strategy for valid quantities
quantity_st = st.floats(
    min_value=0.0001, max_value=1000.0, allow_nan=False, allow_infinity=False
)

# Strategy for ticker symbols
ticker_st = st.from_regex(r"[A-Z]{1,5}", fullmatch=True)

# Strategy for custom threshold hours
threshold_hours_st = st.floats(
    min_value=1.0, max_value=168.0, allow_nan=False, allow_infinity=False
)


# --- Property Tests ---


class TestStalenessDetectionProperties:
    """Property 9: Paper trade staleness detection.

    **Validates: Requirements 6.5**
    """

    @given(
        hours_old=hours_beyond_threshold_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=100)
    def test_trade_older_than_48_hours_flagged_stale(
        self,
        hours_old: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """For ANY open paper trade with last_price_update more than 48 hours
        in the past, flag_stale_trades() SHALL flag it as stale.

        **Validates: Requirements 6.5**
        """
        tracker = PerformanceTracker(user_id="test_user")

        # Create a trade with a fixed "now" time
        base_time = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

        with patch("src.services.performance_tracker._utcnow", return_value=base_time):
            trade = tracker.create_paper_trade(
                recommendation_id="rec-001",
                ticker=ticker,
                entry_price=entry_price,
                quantity=quantity,
            )

        # Advance time so the trade's last_price_update is now > 48 hours old
        current_time = base_time + timedelta(hours=hours_old)

        with patch("src.services.performance_tracker._utcnow", return_value=current_time):
            flagged = tracker.flag_stale_trades()

        # The trade should be flagged as stale
        assert len(flagged) == 1, (
            f"Expected 1 trade flagged stale after {hours_old:.1f} hours, "
            f"got {len(flagged)}"
        )
        assert flagged[0].trade_id == trade.trade_id
        assert flagged[0].status == PaperTradeStatus.STALE, (
            f"Expected status=STALE, got status={flagged[0].status}"
        )

    @given(
        hours_old=hours_within_threshold_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=100)
    def test_trade_within_48_hours_not_flagged_stale(
        self,
        hours_old: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """For ANY open paper trade with last_price_update within 48 hours,
        flag_stale_trades() SHALL NOT flag it as stale.

        **Validates: Requirements 6.5**
        """
        tracker = PerformanceTracker(user_id="test_user")

        # Create a trade with a fixed "now" time
        base_time = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

        with patch("src.services.performance_tracker._utcnow", return_value=base_time):
            tracker.create_paper_trade(
                recommendation_id="rec-001",
                ticker=ticker,
                entry_price=entry_price,
                quantity=quantity,
            )

        # Advance time within the 48-hour window
        current_time = base_time + timedelta(hours=hours_old)

        with patch("src.services.performance_tracker._utcnow", return_value=current_time):
            flagged = tracker.flag_stale_trades()

        # No trade should be flagged
        assert len(flagged) == 0, (
            f"Expected 0 trades flagged stale after only {hours_old:.1f} hours, "
            f"got {len(flagged)} flagged"
        )

    @given(
        hours_old=hours_beyond_threshold_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=100)
    def test_get_stale_trades_detects_stale_trade(
        self,
        hours_old: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """For ANY open paper trade with last_price_update more than 48 hours
        in the past, get_stale_trades() SHALL return it.

        **Validates: Requirements 6.5**
        """
        tracker = PerformanceTracker(user_id="test_user")

        base_time = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

        with patch("src.services.performance_tracker._utcnow", return_value=base_time):
            trade = tracker.create_paper_trade(
                recommendation_id="rec-001",
                ticker=ticker,
                entry_price=entry_price,
                quantity=quantity,
            )

        # Advance time beyond threshold
        current_time = base_time + timedelta(hours=hours_old)

        with patch("src.services.performance_tracker._utcnow", return_value=current_time):
            stale_trades = tracker.get_stale_trades(threshold_hours=48)

        assert len(stale_trades) == 1, (
            f"Expected 1 stale trade after {hours_old:.1f} hours, "
            f"got {len(stale_trades)}"
        )
        assert stale_trades[0].trade_id == trade.trade_id

    @given(
        hours_old=hours_within_threshold_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=100)
    def test_get_stale_trades_excludes_fresh_trade(
        self,
        hours_old: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """For ANY open paper trade with last_price_update within 48 hours,
        get_stale_trades() SHALL NOT return it.

        **Validates: Requirements 6.5**
        """
        tracker = PerformanceTracker(user_id="test_user")

        base_time = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

        with patch("src.services.performance_tracker._utcnow", return_value=base_time):
            tracker.create_paper_trade(
                recommendation_id="rec-001",
                ticker=ticker,
                entry_price=entry_price,
                quantity=quantity,
            )

        # Time within threshold
        current_time = base_time + timedelta(hours=hours_old)

        with patch("src.services.performance_tracker._utcnow", return_value=current_time):
            stale_trades = tracker.get_stale_trades(threshold_hours=48)

        assert len(stale_trades) == 0, (
            f"Expected 0 stale trades after only {hours_old:.1f} hours, "
            f"got {len(stale_trades)}"
        )

    @given(
        threshold_hours=threshold_hours_st,
        entry_price=entry_price_st,
        quantity=quantity_st,
        ticker=ticker_st,
    )
    @settings(max_examples=100)
    def test_get_stale_trades_respects_custom_threshold(
        self,
        threshold_hours: float,
        entry_price: float,
        quantity: float,
        ticker: str,
    ):
        """For ANY custom threshold, get_stale_trades(threshold_hours) SHALL detect
        trades older than the specified threshold and not detect fresher trades.

        **Validates: Requirements 6.5**
        """
        tracker = PerformanceTracker(user_id="test_user")

        base_time = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

        with patch("src.services.performance_tracker._utcnow", return_value=base_time):
            tracker.create_paper_trade(
                recommendation_id="rec-001",
                ticker=ticker,
                entry_price=entry_price,
                quantity=quantity,
            )

        # Time well beyond custom threshold
        current_time = base_time + timedelta(hours=threshold_hours + 1.0)

        with patch("src.services.performance_tracker._utcnow", return_value=current_time):
            stale_trades = tracker.get_stale_trades(threshold_hours=threshold_hours)

        assert len(stale_trades) == 1, (
            f"Expected 1 stale trade with threshold={threshold_hours:.1f}h "
            f"and age={threshold_hours + 1.0:.1f}h, got {len(stale_trades)}"
        )
