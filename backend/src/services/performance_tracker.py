"""Performance Tracker service implementation.

Tracks paper trade P&L, computes win rate, average holding period, and total return.
Updates prices daily and flags stale trades.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from src.models.trading import PaperTrade, PaperTradeStatus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PerformanceSummary:
    """Summary of trading performance metrics."""

    def __init__(
        self,
        total_return: float,
        total_return_pct: float,
        win_rate_pct: float,
        average_holding_days: float,
        closed_trades: int,
        open_trades: int,
        stale_trades: int,
    ) -> None:
        self.total_return = total_return
        self.total_return_pct = total_return_pct
        self.win_rate_pct = win_rate_pct
        self.average_holding_days = average_holding_days
        self.closed_trades = closed_trades
        self.open_trades = open_trades
        self.stale_trades = stale_trades

    def to_dict(self) -> dict:
        """Convert to dictionary representation."""
        return {
            "total_return": self.total_return,
            "total_return_pct": self.total_return_pct,
            "win_rate_pct": self.win_rate_pct,
            "average_holding_days": self.average_holding_days,
            "closed_trades": self.closed_trades,
            "open_trades": self.open_trades,
            "stale_trades": self.stale_trades,
        }


class PerformanceTracker:
    """Tracks paper trade performance.

    Creates paper trade records on recommendation approval, calculates
    unrealised/realised P&L, updates prices, flags stale trades, and
    computes performance summaries.

    Args:
        user_id: Owner user ID. Defaults to "default".
    """

    STALE_THRESHOLD_HOURS = 48

    def __init__(self, user_id: str = "default", initial_investment: float = 10.0) -> None:
        self._user_id = user_id
        self._initial_investment = initial_investment
        self._trades: dict[str, PaperTrade] = {}

    def create_paper_trade(
        self,
        recommendation_id: str,
        ticker: str,
        entry_price: float,
        quantity: float,
    ) -> PaperTrade:
        """Create a new paper trade record on approval.

        Entry price is set to the market price at approval time.
        Initial unrealised P&L is 0 (current_price == entry_price).

        Args:
            recommendation_id: Linked recommendation ID.
            ticker: Standard ticker symbol.
            entry_price: Market price at time of approval (must be >= 0).
            quantity: Number of shares traded (must be > 0).

        Returns:
            The created PaperTrade instance.

        Raises:
            ValueError: If entry_price is negative or quantity is not positive.
        """
        if entry_price < 0:
            raise ValueError(f"Entry price must be non-negative, got {entry_price}")
        if quantity <= 0:
            raise ValueError(f"Quantity must be positive, got {quantity}")

        now = _utcnow()
        trade_id = str(uuid.uuid4())

        trade = PaperTrade(
            trade_id=trade_id,
            user_id=self._user_id,
            recommendation_id=recommendation_id,
            ticker=ticker,
            entry_price=entry_price,
            quantity=quantity,
            entry_date=now,
            current_price=entry_price,
            unrealised_pnl=0.0,
            status=PaperTradeStatus.OPEN,
            last_price_update=now,
        )

        self._trades[trade_id] = trade
        return trade

    def update_trade_price(self, trade_id: str, new_price: float) -> PaperTrade:
        """Update the current price of a trade and recalculate unrealised P&L.

        Updates current_price, unrealised_pnl, and last_price_update timestamp.
        If a stale trade receives a price update, its status is restored to open.

        Args:
            trade_id: Unique trade identifier.
            new_price: New current market price (must be >= 0).

        Returns:
            The updated PaperTrade instance.

        Raises:
            ValueError: If trade_id not found, trade is closed, or price is negative.
        """
        if trade_id not in self._trades:
            raise ValueError(f"Trade not found: {trade_id}")

        trade = self._trades[trade_id]

        if trade.status == PaperTradeStatus.CLOSED:
            raise ValueError(f"Cannot update price on closed trade: {trade_id}")

        if new_price < 0:
            raise ValueError(f"Price must be non-negative, got {new_price}")

        unrealised_pnl = (new_price - trade.entry_price) * trade.quantity

        updated_trade = trade.model_copy(
            update={
                "current_price": new_price,
                "unrealised_pnl": unrealised_pnl,
                "last_price_update": _utcnow(),
                "status": PaperTradeStatus.OPEN,
            }
        )

        self._trades[trade_id] = updated_trade
        return updated_trade

    def close_paper_trade(self, trade_id: str, exit_price: float) -> PaperTrade:
        """Close a trade and calculate realised P&L.

        Marks the trade as closed, sets exit_price and exit_date,
        and calculates realised_pnl = (exit_price - entry_price) × quantity.

        Args:
            trade_id: Unique trade identifier.
            exit_price: Price at which the trade is closed (must be >= 0).

        Returns:
            The closed PaperTrade instance.

        Raises:
            ValueError: If trade_id not found, already closed, or price is negative.
        """
        if trade_id not in self._trades:
            raise ValueError(f"Trade not found: {trade_id}")

        trade = self._trades[trade_id]

        if trade.status == PaperTradeStatus.CLOSED:
            raise ValueError(f"Trade already closed: {trade_id}")

        if exit_price < 0:
            raise ValueError(f"Exit price must be non-negative, got {exit_price}")

        realised_pnl = (exit_price - trade.entry_price) * trade.quantity
        now = _utcnow()

        closed_trade = trade.model_copy(
            update={
                "exit_price": exit_price,
                "exit_date": now,
                "current_price": exit_price,
                "unrealised_pnl": 0.0,
                "realised_pnl": realised_pnl,
                "status": PaperTradeStatus.CLOSED,
                "last_price_update": now,
            }
        )

        self._trades[trade_id] = closed_trade
        return closed_trade

    def flag_stale_trades(self) -> list[PaperTrade]:
        """Flag open trades with no price update within 48 hours as stale.

        Returns:
            List of trades that were flagged as stale.
        """
        now = _utcnow()
        threshold = now - timedelta(hours=self.STALE_THRESHOLD_HOURS)
        flagged: list[PaperTrade] = []

        for trade_id, trade in self._trades.items():
            if trade.status == PaperTradeStatus.OPEN and trade.last_price_update < threshold:
                stale_trade = trade.model_copy(
                    update={"status": PaperTradeStatus.STALE}
                )
                self._trades[trade_id] = stale_trade
                flagged.append(stale_trade)

        return flagged

    def get_performance_summary(self) -> PerformanceSummary:
        """Compute performance summary across all trades.

        Returns:
            PerformanceSummary with:
            - total_return: sum of realised_pnl for closed trades
            - total_return_pct: total_return / initial_investment * 100
            - win_rate_pct: percentage of closed trades with realised_pnl > 0
            - average_holding_days: mean holding period of closed trades in days
            - closed_trades: count of closed trades
            - open_trades: count of open trades
            - stale_trades: count of stale trades
        """
        closed = [t for t in self._trades.values() if t.status == PaperTradeStatus.CLOSED]
        open_trades = [t for t in self._trades.values() if t.status == PaperTradeStatus.OPEN]
        stale = [t for t in self._trades.values() if t.status == PaperTradeStatus.STALE]

        total_return = sum(t.realised_pnl for t in closed if t.realised_pnl is not None)

        if self._initial_investment > 0:
            total_return_pct = (total_return / self._initial_investment) * 100.0
        else:
            total_return_pct = 0.0

        if closed:
            winning = [t for t in closed if t.realised_pnl is not None and t.realised_pnl > 0]
            win_rate_pct = (len(winning) / len(closed)) * 100.0
        else:
            win_rate_pct = 0.0

        if closed:
            holding_days = []
            for t in closed:
                if t.exit_date and t.entry_date:
                    delta = t.exit_date - t.entry_date
                    holding_days.append(delta.total_seconds() / 86400.0)
            average_holding_days = (
                sum(holding_days) / len(holding_days) if holding_days else 0.0
            )
        else:
            average_holding_days = 0.0

        return PerformanceSummary(
            total_return=total_return,
            total_return_pct=total_return_pct,
            win_rate_pct=win_rate_pct,
            average_holding_days=average_holding_days,
            closed_trades=len(closed),
            open_trades=len(open_trades),
            stale_trades=len(stale),
        )

    def close_trade(self, trade_id: str, exit_price: float) -> PaperTrade:
        """Alias for close_paper_trade for backward compatibility."""
        return self.close_paper_trade(trade_id, exit_price)

    def get_stale_trades(self, threshold_hours: float = 48) -> list[PaperTrade]:
        """Get trades with no price update within the specified threshold.

        Returns trades that are open or stale and whose last_price_update
        is older than `threshold_hours` hours ago.

        Args:
            threshold_hours: Number of hours without a price update to
                consider a trade stale. Defaults to 48.

        Returns:
            List of PaperTrade instances that are stale (no update within threshold).
        """
        now = _utcnow()
        threshold = now - timedelta(hours=threshold_hours)
        stale: list[PaperTrade] = []

        for trade in self._trades.values():
            if trade.status == PaperTradeStatus.CLOSED:
                continue
            if trade.last_price_update < threshold:
                stale.append(trade)

        return stale

    def get_open_trades(self) -> list[PaperTrade]:
        """Get all currently open trades.

        Returns:
            List of open PaperTrade instances.
        """
        return [t for t in self._trades.values() if t.status == PaperTradeStatus.OPEN]

    def get_trade(self, trade_id: str) -> Optional[PaperTrade]:
        """Get a trade by its ID.

        Args:
            trade_id: Unique trade identifier.

        Returns:
            The PaperTrade if found, None otherwise.
        """
        return self._trades.get(trade_id)

    def get_all_trades(self) -> list[PaperTrade]:
        """Get all trades regardless of status.

        Returns:
            List of all PaperTrade instances.
        """
        return list(self._trades.values())
