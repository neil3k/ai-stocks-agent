"""Property-based tests for recommendation expiration at 60 minutes.

# Feature: ai-stock-trading-agent, Property 7: Recommendation expiration at 60 minutes

**Validates: Requirements 5.5**

Property 7: Recommendation expiration at 60 minutes
- For ANY time delta >= 60 minutes since created_at, attempting to approve
  raises RecommendationExpiredError and no order is submitted.
- For ANY time delta < 60 minutes since created_at, approval succeeds.
- Expired recommendations cannot be approved (no order submission possible).
"""

from datetime import datetime, timedelta, timezone
from typing import Optional
from unittest.mock import MagicMock

import pytest
from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st

from src.models.recommendation import (
    Action,
    Recommendation,
    RecommendationStatus,
)
from src.services.approval_service import (
    ApprovalService,
    MarketDataProvider,
    RecommendationExpiredError,
    RecommendationStore,
)


# --- Test Helpers ---


class FakeMarketDataProvider(MarketDataProvider):
    """Fake market data provider that returns a fixed price."""

    def __init__(self, price: float = 100.0):
        self._price = price

    def get_current_price(self, ticker: str) -> float:
        return self._price


class InMemoryRecommendationStore(RecommendationStore):
    """In-memory recommendation store for testing."""

    def __init__(self):
        self._store: dict[str, Recommendation] = {}

    def get(self, recommendation_id: str) -> Optional[Recommendation]:
        return self._store.get(recommendation_id)

    def save(self, recommendation: Recommendation) -> None:
        self._store[recommendation.recommendation_id] = recommendation

    def get_pending(self) -> list[Recommendation]:
        return [
            r
            for r in self._store.values()
            if r.status == RecommendationStatus.PENDING
        ]

    def add(self, recommendation: Recommendation) -> None:
        """Add a recommendation to the store (test setup helper)."""
        self._store[recommendation.recommendation_id] = recommendation


def _make_recommendation(
    recommendation_id: str = "rec_001",
    created_at: Optional[datetime] = None,
) -> Recommendation:
    """Create a minimal valid pending recommendation for testing."""
    if created_at is None:
        created_at = datetime.now(timezone.utc)

    return Recommendation(
        recommendation_id=recommendation_id,
        user_id="test_user",
        ticker="AAPL",
        action=Action.BUY,
        conviction_score=75,
        suggested_allocation_gbp=5.0,
        quantity=0.05,
        holding_period_months=12,
        thesis="Strong fundamentals and growth potential.",
        risks=["Market downturn risk", "Sector rotation"],
        sub_scores={"quality": 80, "valuation": 70, "trend": 75, "risk": 65, "upside": 80},
        status=RecommendationStatus.PENDING,
        created_at=created_at,
    )


# --- Hypothesis Strategies ---

# Time delta in minutes: 0 to 180 minutes range
time_delta_minutes_st = st.floats(
    min_value=0.0, max_value=180.0, allow_nan=False, allow_infinity=False
)

# Time delta for expired recommendations: >= 60 minutes
expired_time_delta_st = st.floats(
    min_value=60.0, max_value=180.0, allow_nan=False, allow_infinity=False
)

# Time delta for valid (non-expired) recommendations: < 60 minutes
valid_time_delta_st = st.floats(
    min_value=0.0, max_value=59.99, allow_nan=False, allow_infinity=False
)

# Ticker strategy
ticker_st = st.sampled_from([
    "AAPL", "MSFT", "GOOGL", "AMZN", "VWRL.L", "HSBA.L", "TSLA", "META",
])

# Market price strategy
market_price_st = st.floats(
    min_value=0.01, max_value=10000.0, allow_nan=False, allow_infinity=False
)


# --- Property Tests ---


class TestRecommendationExpiration:
    """Property 7: Recommendation expiration at 60 minutes.

    **Validates: Requirements 5.5**
    """

    @given(delta_minutes=expired_time_delta_st)
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_expired_recommendation_cannot_be_approved(
        self,
        delta_minutes: float,
    ):
        """For ANY time delta >= 60 minutes since created_at, attempting to
        approve raises RecommendationExpiredError.

        **Validates: Requirements 5.5**
        """
        base_time = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        created_at = base_time
        current_time = base_time + timedelta(minutes=delta_minutes)

        recommendation = _make_recommendation(
            recommendation_id="rec_expiry_test",
            created_at=created_at,
        )

        store = InMemoryRecommendationStore()
        store.add(recommendation)

        service = ApprovalService(
            store=store,
            market_data_provider=FakeMarketDataProvider(price=150.0),
            clock=lambda: current_time,
        )

        with pytest.raises(RecommendationExpiredError):
            service.approve_recommendation("rec_expiry_test")

    @given(delta_minutes=valid_time_delta_st, market_price=market_price_st)
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_valid_recommendation_can_be_approved(
        self,
        delta_minutes: float,
        market_price: float,
    ):
        """For ANY time delta < 60 minutes since created_at, approval succeeds
        and the recommendation transitions to approved status.

        **Validates: Requirements 5.5**
        """
        base_time = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        created_at = base_time
        current_time = base_time + timedelta(minutes=delta_minutes)

        recommendation = _make_recommendation(
            recommendation_id="rec_valid_test",
            created_at=created_at,
        )

        store = InMemoryRecommendationStore()
        store.add(recommendation)

        service = ApprovalService(
            store=store,
            market_data_provider=FakeMarketDataProvider(price=market_price),
            clock=lambda: current_time,
        )

        result = service.approve_recommendation("rec_valid_test")

        assert result.status == RecommendationStatus.APPROVED
        assert result.decision_at == current_time
        assert result.entry_price == market_price

    @given(delta_minutes=expired_time_delta_st)
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_check_expiration_marks_expired(
        self,
        delta_minutes: float,
    ):
        """For ANY time delta >= 60 minutes, check_expiration marks the
        recommendation as expired, ensuring no order submission is possible.

        **Validates: Requirements 5.5**
        """
        base_time = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        created_at = base_time
        current_time = base_time + timedelta(minutes=delta_minutes)

        recommendation = _make_recommendation(
            recommendation_id="rec_check_test",
            created_at=created_at,
        )

        store = InMemoryRecommendationStore()
        store.add(recommendation)

        service = ApprovalService(
            store=store,
            market_data_provider=FakeMarketDataProvider(price=150.0),
            clock=lambda: current_time,
        )

        result = service.check_expiration("rec_check_test")

        assert result.status == RecommendationStatus.EXPIRED
        assert result.decision_at == current_time

    @given(delta_minutes=expired_time_delta_st)
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_expired_recommendation_no_order_submission(
        self,
        delta_minutes: float,
    ):
        """For ANY expired recommendation, attempting approval after expiration
        raises RecommendationExpiredError, ensuring no order can be submitted.

        **Validates: Requirements 5.5**
        """
        base_time = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        created_at = base_time
        current_time = base_time + timedelta(minutes=delta_minutes)

        recommendation = _make_recommendation(
            recommendation_id="rec_no_order_test",
            created_at=created_at,
        )

        store = InMemoryRecommendationStore()
        store.add(recommendation)

        # First, mark as expired via check_expiration
        service = ApprovalService(
            store=store,
            market_data_provider=FakeMarketDataProvider(price=150.0),
            clock=lambda: current_time,
        )
        service.check_expiration("rec_no_order_test")

        # Now attempt approval - should raise since it's already expired
        with pytest.raises(RecommendationExpiredError):
            service.approve_recommendation("rec_no_order_test")

    @given(delta_minutes=valid_time_delta_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_check_expiration_does_not_expire_valid(
        self,
        delta_minutes: float,
    ):
        """For ANY time delta < 60 minutes, check_expiration does NOT mark
        the recommendation as expired — it remains pending and actionable.

        **Validates: Requirements 5.5**
        """
        base_time = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        created_at = base_time
        current_time = base_time + timedelta(minutes=delta_minutes)

        recommendation = _make_recommendation(
            recommendation_id="rec_still_valid",
            created_at=created_at,
        )

        store = InMemoryRecommendationStore()
        store.add(recommendation)

        service = ApprovalService(
            store=store,
            market_data_provider=FakeMarketDataProvider(price=150.0),
            clock=lambda: current_time,
        )

        result = service.check_expiration("rec_still_valid")

        assert result.status == RecommendationStatus.PENDING
        assert result.decision_at is None
