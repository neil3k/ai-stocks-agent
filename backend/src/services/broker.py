"""Abstract interface for the Broker Client."""

from abc import ABC, abstractmethod

from src.models.trading import Order, OrderResult


class PendingOrder(ABC):
    """Represents a pending order from Trading 212."""

    pass


class BrokerClient(ABC):
    """Communicates with the Trading 212 API.

    Handles ticker resolution, order formatting, rate limiting,
    and idempotency protection. Supports both Demo and Live environments.
    """

    @abstractmethod
    def resolve_ticker(self, standard_ticker: str) -> str:
        """Resolve a standard ticker to Trading 212 format.

        Args:
            standard_ticker: Standard ticker symbol (e.g. "AAPL", "VWRL.L").

        Returns:
            Trading 212 ticker (e.g. "AAPL_US_EQ", "VWRL_EQ").

        Raises:
            InstrumentNotAvailableError: If ticker not found in instrument cache.
        """
        ...

    @abstractmethod
    def submit_order(self, order: Order) -> OrderResult:
        """Submit an order with rate limiting and idempotency protection.

        Args:
            order: Formatted order for Trading 212.

        Returns:
            OrderResult with fill details or error information.

        Raises:
            DuplicateOrderError: If idempotency key already marked as submitted.
            PendingOrderLimitError: If ticker has 50+ pending orders.
        """
        ...

    @abstractmethod
    def get_pending_orders(self) -> list:
        """Fetch current pending orders from Trading 212.

        Returns:
            List of pending orders.
        """
        ...
