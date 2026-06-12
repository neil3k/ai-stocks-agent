"""Approval Service: Human approval workflow for recommendations.

Implements the human-in-the-loop approval/rejection/expiration logic.
No orders are ever submitted without explicit human approval.

Requirements: 5.1, 5.2, 5.3, 5.4, 5.5
"""

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import Optional

from src.models.recommendation import Recommendation, RecommendationStatus

logger = logging.getLogger(__name__)

# Expiration window: 60 minutes from creation
_EXPIRATION_MINUTES: int = 60


def _utcnow() -> datetime:
    """Return current UTC time (mockable for testing)."""
    return datetime.now(timezone.utc)


class MarketDataProvider(ABC):
    """Abstract interface for fetching current market price.

    Used by the approval service to record entry price at approval time.
    """

    @abstractmethod
    def get_current_price(self, ticker: str) -> float:
        """Get the current market price for a ticker.

        Args:
            ticker: Standard ticker symbol.

        Returns:
            Current market price as a float.

        Raises:
            Exception: If price cannot be fetched.
        """
        ...


class RecommendationStore(ABC):
    """Abstract interface for persisting recommendation state.

    Used by the approval service to load and save recommendations.
    """

    @abstractmethod
    def get(self, recommendation_id: str) -> Optional[Recommendation]:
        """Fetch a recommendation by ID.

        Args:
            recommendation_id: Unique recommendation identifier.

        Returns:
            The Recommendation if found, None otherwise.
        """
        ...

    @abstractmethod
    def save(self, recommendation: Recommendation) -> None:
        """Persist a recommendation (create or update).

        Args:
            recommendation: The recommendation to save.
        """
        ...

    @abstractmethod
    def get_pending(self) -> list[Recommendation]:
        """Fetch all recommendations with status 'pending'.

        Returns:
            List of pending recommendations.
        """
        ...


class RecommendationNotFoundError(Exception):
    """Raised when a recommendation ID does not exist."""

    def __init__(self, recommendation_id: str):
        self.recommendation_id = recommendation_id
        super().__init__(
            f"Recommendation '{recommendation_id}' not found."
        )


class RecommendationExpiredError(Exception):
    """Raised when attempting to approve/reject an expired recommendation."""

    def __init__(self, recommendation_id: str):
        self.recommendation_id = recommendation_id
        super().__init__(
            f"Recommendation '{recommendation_id}' has expired. "
            f"A new recommendation cycle is required."
        )


class RecommendationAlreadyDecidedError(Exception):
    """Raised when a recommendation has already been approved/rejected."""

    def __init__(self, recommendation_id: str, status: str):
        self.recommendation_id = recommendation_id
        self.status = status
        super().__init__(
            f"Recommendation '{recommendation_id}' has already been "
            f"{status}. Cannot modify decision."
        )


class ApprovalService:
    """Human approval workflow for trade recommendations.

    Enforces the human-in-the-loop requirement: no orders are submitted
    without explicit human approval. Manages recommendation lifecycle
    through pending → approved/rejected/expired transitions.

    Expiration: 60 minutes from creation timestamp. Once expired, a
    recommendation cannot be approved — a new recommendation cycle
    is required.

    Args:
        store: RecommendationStore for persisting state.
        market_data_provider: Provider for current market prices.
        clock: Optional callable returning current UTC time (for testing).
    """

    def __init__(
        self,
        store: RecommendationStore,
        market_data_provider: MarketDataProvider,
        clock=None,
    ) -> None:
        self._store = store
        self._market_data_provider = market_data_provider
        self._clock = clock or _utcnow

    def is_approval_required(self, recommendation: Recommendation) -> bool:
        """Check whether human approval is required for a recommendation.

        Always returns True — the system never submits orders autonomously.
        This enforces the human-in-the-loop requirement (Requirement 5.2).

        Args:
            recommendation: The recommendation to check.

        Returns:
            Always True.
        """
        return True

    def get_recommendation(self, recommendation_id: str) -> Recommendation:
        """Fetch a recommendation by ID.

        Args:
            recommendation_id: Unique recommendation identifier.

        Returns:
            The Recommendation.

        Raises:
            RecommendationNotFoundError: If the ID does not exist.
        """
        recommendation = self._store.get(recommendation_id)
        if recommendation is None:
            raise RecommendationNotFoundError(recommendation_id)
        return recommendation

    def approve_recommendation(self, recommendation_id: str) -> Recommendation:
        """Approve a pending recommendation.

        Updates status to 'approved', records decision timestamp and
        entry price from current market price. On approval, the caller
        proceeds to order submission.

        Args:
            recommendation_id: Unique recommendation identifier.

        Returns:
            The updated Recommendation with status='approved',
            decision_at timestamp, and entry_price.

        Raises:
            RecommendationNotFoundError: If the ID does not exist.
            RecommendationExpiredError: If the recommendation has expired.
            RecommendationAlreadyDecidedError: If already approved/rejected.
        """
        recommendation = self._get_and_validate_for_decision(recommendation_id)

        now = self._clock()

        # Fetch current market price as entry price
        entry_price = self._market_data_provider.get_current_price(
            recommendation.ticker
        )

        # Update recommendation
        recommendation.status = RecommendationStatus.APPROVED
        recommendation.decision_at = now
        recommendation.entry_price = entry_price

        self._store.save(recommendation)

        logger.info(
            f"Recommendation '{recommendation_id}' approved at {now.isoformat()}. "
            f"Ticker: {recommendation.ticker}, Entry price: {entry_price}"
        )

        return recommendation

    def reject_recommendation(self, recommendation_id: str) -> Recommendation:
        """Reject a pending recommendation.

        Updates status to 'rejected' and records decision timestamp.
        No further action is taken on rejection.

        Args:
            recommendation_id: Unique recommendation identifier.

        Returns:
            The updated Recommendation with status='rejected' and
            decision_at timestamp.

        Raises:
            RecommendationNotFoundError: If the ID does not exist.
            RecommendationExpiredError: If the recommendation has expired.
            RecommendationAlreadyDecidedError: If already approved/rejected.
        """
        recommendation = self._get_and_validate_for_decision(recommendation_id)

        now = self._clock()

        recommendation.status = RecommendationStatus.REJECTED
        recommendation.decision_at = now

        self._store.save(recommendation)

        logger.info(
            f"Recommendation '{recommendation_id}' rejected at {now.isoformat()}. "
            f"Ticker: {recommendation.ticker}"
        )

        return recommendation

    def check_expiration(self, recommendation_id: str) -> Recommendation:
        """Check if a recommendation has expired and update if so.

        A recommendation expires 60 minutes after its created_at timestamp.
        Once expired, it cannot be approved — a new recommendation cycle
        is required.

        Args:
            recommendation_id: Unique recommendation identifier.

        Returns:
            The recommendation (possibly updated with status='expired').

        Raises:
            RecommendationNotFoundError: If the ID does not exist.
        """
        recommendation = self.get_recommendation(recommendation_id)

        if recommendation.status != RecommendationStatus.PENDING:
            return recommendation

        if self._is_expired(recommendation):
            recommendation.status = RecommendationStatus.EXPIRED
            recommendation.decision_at = self._clock()
            self._store.save(recommendation)

            logger.info(
                f"Recommendation '{recommendation_id}' expired. "
                f"Created at: {recommendation.created_at.isoformat()}, "
                f"Ticker: {recommendation.ticker}"
            )

        return recommendation

    def expire_stale_recommendations(self) -> list[Recommendation]:
        """Batch check all pending recommendations for expiration.

        Iterates through all pending recommendations and marks any that
        have exceeded the 60-minute window as expired.

        Returns:
            List of recommendations that were marked as expired.
        """
        pending = self._store.get_pending()
        expired_list: list[Recommendation] = []

        for recommendation in pending:
            if self._is_expired(recommendation):
                recommendation.status = RecommendationStatus.EXPIRED
                recommendation.decision_at = self._clock()
                self._store.save(recommendation)
                expired_list.append(recommendation)

                logger.info(
                    f"Recommendation '{recommendation.recommendation_id}' "
                    f"expired (batch). Ticker: {recommendation.ticker}"
                )

        if expired_list:
            logger.info(
                f"Expired {len(expired_list)} stale recommendation(s) in batch."
            )

        return expired_list

    def _get_and_validate_for_decision(
        self, recommendation_id: str
    ) -> Recommendation:
        """Get a recommendation and validate it can be approved/rejected.

        Checks:
        1. Recommendation exists
        2. Recommendation is still pending (not already decided)
        3. Recommendation has not expired

        Args:
            recommendation_id: Unique recommendation identifier.

        Returns:
            The valid pending Recommendation.

        Raises:
            RecommendationNotFoundError: If not found.
            RecommendationAlreadyDecidedError: If already approved/rejected/expired.
            RecommendationExpiredError: If past the 60-minute window.
        """
        recommendation = self.get_recommendation(recommendation_id)

        # Check if already decided
        if recommendation.status == RecommendationStatus.APPROVED:
            raise RecommendationAlreadyDecidedError(
                recommendation_id, "approved"
            )
        if recommendation.status == RecommendationStatus.REJECTED:
            raise RecommendationAlreadyDecidedError(
                recommendation_id, "rejected"
            )
        if recommendation.status == RecommendationStatus.EXPIRED:
            raise RecommendationExpiredError(recommendation_id)

        # Check expiration (pending but past the window)
        if self._is_expired(recommendation):
            # Mark as expired before raising
            recommendation.status = RecommendationStatus.EXPIRED
            recommendation.decision_at = self._clock()
            self._store.save(recommendation)
            raise RecommendationExpiredError(recommendation_id)

        return recommendation

    def _is_expired(self, recommendation: Recommendation) -> bool:
        """Check if a recommendation has passed the 60-minute window.

        Args:
            recommendation: The recommendation to check.

        Returns:
            True if created_at + 60 minutes < now.
        """
        now = self._clock()
        expiration_time = recommendation.created_at + timedelta(
            minutes=_EXPIRATION_MINUTES
        )
        return now >= expiration_time
