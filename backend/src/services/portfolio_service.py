"""Portfolio Service implementation.

Manages portfolio state including positions, cash balance, and total account value.
Provides methods for querying and mutating portfolio state.
"""

from datetime import datetime, timezone
from typing import Any, Optional

from src.models.portfolio import Portfolio, Position


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PortfolioService:
    """Manages portfolio state: positions, cash balance, total account value.

    The service tracks open positions, calculates position values
    (quantity × current_price), and maintains cash balance accounting.
    Total account value = sum(position.current_value) + available_cash.

    Integrates with the risk engine via:
    - total_account_value() for 50% position limit check
    - available_cash() for 10% reserve check
    - open_positions_count() for 3 position limit check

    Args:
        initial_cash: Starting cash balance in GBP. Defaults to 10.0.
        user_id: Owner user ID. Defaults to "default".
    """

    def __init__(self, initial_cash: float = 10.0, user_id: str = "default") -> None:
        self._user_id = user_id
        self._initial_cash = initial_cash
        self._positions: dict[str, Position] = {}
        self._available_cash = initial_cash

    # ──────────────────────────────────────────────────────────────────────
    # Query methods
    # ──────────────────────────────────────────────────────────────────────

    def get_portfolio(self) -> Portfolio:
        """Return the current portfolio state.

        Returns:
            Portfolio with current positions, cash balance, and total value.
        """
        positions = list(self._positions.values())
        total_value = self._calculate_total_value()
        return Portfolio(
            user_id=self._user_id,
            positions=positions,
            available_cash=self._available_cash,
            total_value=total_value,
            overall_return_pct=self.calculate_overall_return_pct(),
            last_updated=_utcnow(),
        )

    def get_portfolio_summary(self) -> dict[str, Any]:
        """Return full portfolio state formatted for the dashboard.

        Returns a dictionary containing:
        - total_value: total account value (cash + positions)
        - available_cash: current cash balance in GBP
        - overall_return_pct: percentage return from initial investment
        - open_positions_count: number of distinct open positions
        - positions: list of position details with per-position P&L

        Returns:
            Dictionary with full portfolio summary.
        """
        total_value = self._calculate_total_value()
        positions_summary = []
        for pos in self._positions.values():
            positions_summary.append({
                "ticker": pos.ticker,
                "trading212_ticker": pos.trading212_ticker,
                "quantity": pos.quantity,
                "average_cost": pos.average_cost,
                "current_price": pos.current_price,
                "current_value": pos.current_value,
                "unrealised_pnl": pos.unrealised_pnl,
                "unrealised_pnl_pct": (
                    ((pos.current_price - pos.average_cost) / pos.average_cost * 100.0)
                    if pos.average_cost > 0
                    else 0.0
                ),
                "last_updated": pos.last_updated.isoformat(),
            })

        return {
            "total_value": total_value,
            "available_cash": self._available_cash,
            "overall_return_pct": self.calculate_overall_return_pct(),
            "open_positions_count": len(self._positions),
            "positions": positions_summary,
        }

    def get_total_value(self) -> float:
        """Return total account value: sum of all position values + cash.

        Returns:
            Total account value in GBP.
        """
        return self._calculate_total_value()

    def total_account_value(self) -> float:
        """Return total account value for risk engine 50% position limit check.

        Alias for get_total_value() to match risk engine interface expectations.

        Returns:
            Total account value in GBP.
        """
        return self._calculate_total_value()

    def get_available_cash(self) -> float:
        """Return available cash balance.

        Returns:
            Cash balance in GBP.
        """
        return self._available_cash

    def available_cash(self) -> float:
        """Return available cash for risk engine 10% reserve check.

        Alias for get_available_cash() to match risk engine interface expectations.

        Returns:
            Cash balance in GBP.
        """
        return self._available_cash

    def get_position_count(self) -> int:
        """Return count of distinct open positions.

        Each unique ticker counts as one position regardless of how many
        times it has been purchased.

        Returns:
            Number of distinct open positions.
        """
        return len(self._positions)

    def open_positions_count(self) -> int:
        """Return open positions count for risk engine 3 position limit check.

        Alias for get_position_count() to match risk engine interface expectations.

        Returns:
            Number of distinct open positions.
        """
        return len(self._positions)

    def get_position(self, ticker: str) -> Optional[Position]:
        """Get a position by ticker symbol.

        Args:
            ticker: Standard ticker symbol.

        Returns:
            The Position if found, None otherwise.
        """
        return self._positions.get(ticker)

    # ──────────────────────────────────────────────────────────────────────
    # Mutation methods
    # ──────────────────────────────────────────────────────────────────────

    def update_price(self, ticker: str, new_price: float) -> None:
        """Update the current market price of a position and recalculate value/P&L.

        Args:
            ticker: Standard ticker symbol.
            new_price: New current market price.

        Raises:
            ValueError: If the ticker is not found in the portfolio.
        """
        self.update_position_price(ticker, new_price)

    def update_position_price(self, ticker: str, new_price: float) -> None:
        """Update the current price of a position and recalculate value/P&L.

        Args:
            ticker: Standard ticker symbol.
            new_price: New current market price.

        Raises:
            ValueError: If the ticker is not found in the portfolio.
        """
        if ticker not in self._positions:
            raise ValueError(f"Position not found: {ticker}")

        position = self._positions[ticker]
        current_value = position.quantity * new_price
        unrealised_pnl = (new_price - position.average_cost) * position.quantity

        self._positions[ticker] = Position(
            ticker=position.ticker,
            trading212_ticker=position.trading212_ticker,
            quantity=position.quantity,
            average_cost=position.average_cost,
            current_price=new_price,
            current_value=current_value,
            unrealised_pnl=unrealised_pnl,
            last_updated=_utcnow(),
        )

    def add_position(self, ticker: str, quantity: float, price: float) -> None:
        """Add a new position or increase an existing one (when a buy is executed).

        If the ticker already exists, the quantity is added and the average cost
        is recalculated as a weighted average.

        Args:
            ticker: Standard ticker symbol.
            quantity: Number of shares to add (must be positive).
            price: Purchase price per share.

        Raises:
            ValueError: If quantity or price is not positive.
        """
        if quantity <= 0:
            raise ValueError(f"Quantity must be positive, got {quantity}")
        if price <= 0:
            raise ValueError(f"Price must be positive, got {price}")

        if ticker in self._positions:
            existing = self._positions[ticker]
            new_quantity = existing.quantity + quantity
            # Weighted average cost
            new_average_cost = (
                (existing.average_cost * existing.quantity) + (price * quantity)
            ) / new_quantity
            current_price = existing.current_price
            current_value = new_quantity * current_price
            unrealised_pnl = (current_price - new_average_cost) * new_quantity

            self._positions[ticker] = Position(
                ticker=ticker,
                trading212_ticker=existing.trading212_ticker,
                quantity=new_quantity,
                average_cost=new_average_cost,
                current_price=current_price,
                current_value=current_value,
                unrealised_pnl=unrealised_pnl,
                last_updated=_utcnow(),
            )
        else:
            current_value = quantity * price
            self._positions[ticker] = Position(
                ticker=ticker,
                quantity=quantity,
                average_cost=price,
                current_price=price,
                current_value=current_value,
                unrealised_pnl=0.0,
                last_updated=_utcnow(),
            )

    def remove_position(self, ticker: str, quantity: Optional[float] = None, price: Optional[float] = None) -> None:
        """Remove a position partially or fully (when a sell is executed).

        If quantity is None or equals the full position quantity, the entire
        position is removed. Otherwise, a partial sell reduces the quantity
        while preserving the average cost.

        Args:
            ticker: Standard ticker symbol.
            quantity: Number of shares to sell. If None, sells all shares.
            price: Sale price per share (used to update current_price on partial sell).

        Raises:
            ValueError: If the ticker is not found in the portfolio.
            ValueError: If quantity is not positive.
            ValueError: If quantity exceeds the held quantity.
        """
        if ticker not in self._positions:
            raise ValueError(f"Position not found: {ticker}")

        position = self._positions[ticker]

        # Full removal when no quantity specified
        if quantity is None:
            del self._positions[ticker]
            return

        if quantity <= 0:
            raise ValueError(f"Quantity must be positive, got {quantity}")

        if quantity > position.quantity:
            raise ValueError(
                f"Cannot sell {quantity} shares of {ticker}: "
                f"only {position.quantity} held"
            )

        # Full sell if quantity matches held quantity (within floating point tolerance)
        if abs(quantity - position.quantity) < 1e-10:
            del self._positions[ticker]
            return

        # Partial sell: reduce quantity, keep average_cost unchanged
        new_quantity = position.quantity - quantity
        current_price = price if price is not None else position.current_price
        current_value = new_quantity * current_price
        unrealised_pnl = (current_price - position.average_cost) * new_quantity

        self._positions[ticker] = Position(
            ticker=position.ticker,
            trading212_ticker=position.trading212_ticker,
            quantity=new_quantity,
            average_cost=position.average_cost,
            current_price=current_price,
            current_value=current_value,
            unrealised_pnl=unrealised_pnl,
            last_updated=_utcnow(),
        )

    def deduct_cash(self, amount: float) -> None:
        """Reduce cash balance by the specified amount.

        Args:
            amount: Amount to deduct in GBP (must be positive).

        Raises:
            ValueError: If amount is not positive or exceeds available cash.
        """
        if amount <= 0:
            raise ValueError(f"Amount must be positive, got {amount}")
        if amount > self._available_cash:
            raise ValueError(
                f"Insufficient cash: attempted to deduct £{amount:.2f} "
                f"but only £{self._available_cash:.2f} available"
            )
        self._available_cash -= amount

    def add_cash(self, amount: float) -> None:
        """Increase cash balance by the specified amount.

        Args:
            amount: Amount to add in GBP (must be positive).

        Raises:
            ValueError: If amount is not positive.
        """
        if amount <= 0:
            raise ValueError(f"Amount must be positive, got {amount}")
        self._available_cash += amount

    # ──────────────────────────────────────────────────────────────────────
    # Calculation helpers
    # ──────────────────────────────────────────────────────────────────────

    def calculate_position_value(self, position: Position) -> float:
        """Calculate the current value of a position.

        Value is computed as quantity × current_price.

        Args:
            position: The Position to calculate value for.

        Returns:
            Position value in GBP.
        """
        return position.quantity * position.current_price

    def calculate_overall_return_pct(self) -> float:
        """Calculate overall return as a percentage from initial investment.

        Return percentage = ((total_value - initial_cash) / initial_cash) * 100

        Returns:
            Percentage return from initial investment.
            Returns 0.0 if initial cash is zero (avoid division by zero).
        """
        if self._initial_cash == 0.0:
            return 0.0
        total_value = self._calculate_total_value()
        return ((total_value - self._initial_cash) / self._initial_cash) * 100.0

    def _calculate_total_value(self) -> float:
        """Calculate total account value: positions + cash.

        Returns:
            Total value in GBP.
        """
        positions_value = sum(pos.current_value for pos in self._positions.values())
        return positions_value + self._available_cash
