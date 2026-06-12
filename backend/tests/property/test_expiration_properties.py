# Feature: ai-stock-trading-agent, Property 7: Recommendation expiration at 60 minutes
"""Property-based tests for recommendation expiration at 60 minutes.

**Validates: Requirements 5.5**

Property 7: Recommendation expiration at 60 minutes
- For ANY recommendation that has not received human approval or rejection,
  if 60 minutes have elapsed since creation, the recommendation SHALL be
  marked as expired and SHALL NOT be actionable.
- Recommendations within 60 minutes SHALL remain pending and actionable.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional
from unittest.mock import MagicMock

from hypothesis import given, settings, assume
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


# --- Hypothesis Strategies ---

# Strategy for ticker symbols
ticker_st = st.from_regex(r"[A-Z]{1,5}", fullmatch=True)

# Strategy for conviction scores (valid range 0-100)
conviction_score_st = st.integers(min_value=0, max_value=100)

# Strategy for positive quantities
quantity_st = st.floats(
    min_value=0.001, max_value=10000.0, allow_nan=False, allow_infinity=False
)

# Strategy for allocation in GBP
allocation_st = st.floats(
    min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False
)

# Strategy for holding period (>= 1 month)
holding_period_st = st.integers(min_value=1, max_value=120)

# Strategy for minutes elapsed BEYOND 60 (expired territory: 60 to 1440 minutes)
expired_minutes_st = st.integers(min_value=60, max_value=1440)

# Strategy for minutes elapsed WITHIN 60 (still pending: 0 to 59 minutes)
pending_minutes_st = st.integers(min_value=0, max_value=59)


@st.composite
def pending_recommendation_st(draw):
    """Generate a pending Recommendation with a fixed creation time."""
    ticker = draw(ticker_st)
    conviction = draw(conviction_score_st)
    quantity = draw(quantity_st)
    allocation = draw(allocation_st)
    holding_period = draw(holding_period_st)

    # Use a fixed base time for the creation timestamp
    created_at = datetime(2024, 6, 15, 10, 0, 0, tzinfo=timezone.utc)

    return Recommendation(
        recommendation_id=f"rec_{ticker}_{conviction}",
        user_id="test_user",
        ticker=ticker,
        action=Action.BUY,
        conviction_score=conviction,
        suggested_allocation_gbp=allocation,
        quantity=quantity,
        holding_period_months=holding_period,
        thesis="Test thesis for property testing.",
        risks=["Risk 1", "Risk 2"],
        status=RecommendationStatus.PENDING,
        created_at=created_at,
    )


# --- Helper ---


def _create_approval_service(
    recommendation: Recommendation, now: datetime
) -> ApprovalService:
    """Create an ApprovalService with mocked store and market data.

    Args:
        recommendation: The recommendation to return from the store.
        now: The current time to use for the clock.

    Returns:
        Configured ApprovalService with in-memory store.
    """
    # Mock store
    store = MagicMock(spec=RecommendationStore)
    store.get.return_value = recommendation
    store.get_pending.return_value = [recommendation]

    # Mock market data provider
    market_data = MagicMock(spec=MarketDataProvider)
    market_data.get_current_price.return_value = 100.0

    # Fixed clock
    clock = lambda: now

    return ApprovalService(
        store=store, market_data_provider=market_data, clock=clock
    )


# --- Test Class ---


class TestRecommendationExpirationProperties:
    """Property 7: Recommendation expiration at 60 minutes.

    **Validates: Requirements 5.5**
    """

    @given(
        recommendation=pending_recommendation_st(),
        minutes_past_expiry=expired_minutes_st,
    )
    @settings(max_examples=100)
    def test_expired_recommendation_marked_as_expired(
        self,
        recommendation: Recommendation,
        minutes_past_expiry: int,
    ):
        """For ANY pending recommendation where >= 60 minutes have elapsed,
        check_expiration SHALL mark it as expired.

        **Validates: Requirements 5.5**
        """
        # Set clock to created_at + minutes_past_expiry (>= 60 min)
        now = recommendation.created_at + timedelta(minutes=minutes_past_expiry)

        service = _create_approval_service(recommendation, now)
        result = service.check_expiration(recommendation.recommendation_id)

        assert result.status == RecommendationStatus.EXPIRED, (
            f"Recommendation should be expired after {minutes_past_expiry} minutes, "
            f"but status is {result.status}"
        )

    @given(
        recommendation=pending_recommendation_st(),
        minutes_past_expiry=expired_minutes_st,
    )
    @settings(max_examples=100)
    def test_expired_recommendation_not_approvable(
        self,
        recommendation: Recommendation,
        minutes_past_expiry: int,
    ):
        """For ANY pending recommendation where >= 60 minutes have elapsed,
        approve_recommendation SHALL raise RecommendationExpiredError.

        The recommendation SHALL NOT be actionable once expired.

        **Validates: Requirements 5.5**
        """
        # Set clock to created_at + minutes_past_expiry (>= 60 min)
        now = recommendation.created_at + timedelta(minutes=minutes_past_expiry)

        service = _create_approval_service(recommendation, now)

        try:
            service.approve_recommendation(recommendation.recommendation_id)
            assert False, (
                f"Expected RecommendationExpiredError after {minutes_past_expiry} "
                f"minutes but approval succeeded"
            )
        except RecommendationExpiredError:
            pass  # Expected

    @given(
        recommendation=pending_recommendation_st(),
        minutes_elapsed=pending_minutes_st,
    )
    @settings(max_examples=100)
    def test_pending_recommendation_remains_actionable(
        self,
        recommendation: Recommendation,
        minutes_elapsed: int,
    ):
        """For ANY pending recommendation where < 60 minutes have elapsed,
        the recommendation SHALL remain pending and actionable (approvable).

        **Validates: Requirements 5.5**
        """
        # Set clock to created_at + minutes_elapsed (< 60 min)
        now = recommendation.created_at + timedelta(minutes=minutes_elapsed)

        service = _create_approval_service(recommendation, now)

        # check_expiration should NOT mark it as expired
        result = service.check_expiration(recommendation.recommendation_id)
        assert result.status == RecommendationStatus.PENDING, (
            f"Recommendation should remain pending after {minutes_elapsed} minutes, "
            f"but status is {result.status}"
        )

        # approve_recommendation should succeed (no exception)
        approved = service.approve_recommendation(recommendation.recommendation_id)
        assert approved.status == RecommendationStatus.APPROVED, (
            f"Recommendation should be approvable after {minutes_elapsed} minutes, "
            f"but status is {approved.status}"
        )

    @given(
        recommendation=pending_recommendation_st(),
        minutes_past_expiry=expired_minutes_st,
    )
    @settings(max_examples=100)
    def test_expired_recommendation_not_rejectable(
        self,
        recommendation: Recommendation,
        minutes_past_expiry: int,
    ):
        """For ANY pending recommendation where >= 60 minutes have elapsed,
        reject_recommendation SHALL also raise RecommendationExpiredError.

        Expired recommendations are not actionable in any way.

        **Validates: Requirements 5.5**
        """
        # Set clock to created_at + minutes_past_expiry (>= 60 min)
        now = recommendation.created_at + timedelta(minutes=minutes_past_expiry)

        service = _create_approval_service(recommendation, now)

        try:
            service.reject_recommendation(recommendation.recommendation_id)
            assert False, (
                f"Expected RecommendationExpiredError after {minutes_past_expiry} "
                f"minutes but rejection succeeded"
            )
        except RecommendationExpiredError:
            pass  # Expected
