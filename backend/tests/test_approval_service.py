"""Unit tests for ApprovalService."""

from datetime import datetime, timedelta, timezone
from typing import Optional

import pytest

from src.models.recommendation import (
    Action,
    OrderStatus,
    Recommendation,
    RecommendationStatus,
)
from src.services.approval_service import (
    ApprovalService,
    MarketDataProvider,
    RecommendationAlreadyDecidedError,
    RecommendationExpiredError,
    RecommendationNotFoundError,
    RecommendationStore,
)


# --- Test Doubles ---


class FakeMarketDataProvider(MarketDataProvider):
    """Fake market data provider that returns a configurable price."""

    def __init__(self, price: float = 150.0):
        self.price = price
        self.calls: list[str] = []

    def get_current_price(self, ticker: str) -> float:
        self.calls.append(ticker)
        return self.price


class FakeRecommendationStore(RecommendationStore):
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
        """Helper to seed the store."""
        self._store[recommendation.recommendation_id] = recommendation


# --- Fixtures ---


def _make_recommendation(
    recommendation_id: str = "rec_001",
    ticker: str = "AAPL",
    status: RecommendationStatus = RecommendationStatus.PENDING,
    created_at: Optional[datetime] = None,
) -> Recommendation:
    """Create a recommendation for testing."""
    if created_at is None:
        created_at = datetime.now(timezone.utc)

    return Recommendation(
        recommendation_id=recommendation_id,
        user_id="test_user",
        ticker=ticker,
        action=Action.BUY,
        conviction_score=75,
        suggested_allocation_gbp=5.0,
        quantity=0.0285,
        holding_period_months=12,
        thesis="Strong growth potential based on fundamentals.",
        risks=["Valuation above sector median", "China revenue exposure"],
        sub_scores={"quality": 80, "valuation": 70, "trend": 75},
        status=status,
        created_at=created_at,
    )


@pytest.fixture
def store():
    return FakeRecommendationStore()


@pytest.fixture
def market_data():
    return FakeMarketDataProvider(price=185.50)


@pytest.fixture
def fixed_clock():
    """Returns a clock that always returns a fixed time."""
    fixed_time = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)

    def clock():
        return fixed_time

    return clock


@pytest.fixture
def service(store, market_data, fixed_clock):
    return ApprovalService(
        store=store,
        market_data_provider=market_data,
        clock=fixed_clock,
    )


# --- Tests: is_approval_required ---


class TestIsApprovalRequired:
    """Tests for is_approval_required (always True)."""

    def test_always_returns_true(self, service, store):
        rec = _make_recommendation()
        assert service.is_approval_required(rec) is True

    def test_true_for_buy(self, service):
        rec = _make_recommendation()
        rec.action = Action.BUY
        assert service.is_approval_required(rec) is True

    def test_true_for_sell(self, service):
        rec = _make_recommendation()
        rec.action = Action.SELL
        assert service.is_approval_required(rec) is True

    def test_true_for_hold(self, service):
        rec = _make_recommendation()
        rec.action = Action.HOLD
        assert service.is_approval_required(rec) is True

    def test_true_for_wait(self, service):
        rec = _make_recommendation()
        rec.action = Action.WAIT
        assert service.is_approval_required(rec) is True


# --- Tests: get_recommendation ---


class TestGetRecommendation:
    """Tests for get_recommendation."""

    def test_existing_recommendation(self, service, store):
        rec = _make_recommendation(recommendation_id="rec_100")
        store.add(rec)

        result = service.get_recommendation("rec_100")
        assert result.recommendation_id == "rec_100"
        assert result.ticker == "AAPL"

    def test_nonexistent_recommendation(self, service):
        with pytest.raises(RecommendationNotFoundError) as exc_info:
            service.get_recommendation("nonexistent_id")
        assert exc_info.value.recommendation_id == "nonexistent_id"


# --- Tests: approve_recommendation ---


class TestApproveRecommendation:
    """Tests for approve_recommendation."""

    def test_approve_pending_recommendation(self, service, store, market_data):
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        result = service.approve_recommendation("rec_001")

        assert result.status == RecommendationStatus.APPROVED
        assert result.decision_at == datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        assert result.entry_price == 185.50

    def test_approve_records_entry_price_from_market(self, service, store, market_data):
        market_data.price = 200.0
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(ticker="MSFT", created_at=created_at)
        store.add(rec)

        result = service.approve_recommendation("rec_001")

        assert result.entry_price == 200.0
        assert "MSFT" in market_data.calls

    def test_approve_persists_to_store(self, service, store):
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        service.approve_recommendation("rec_001")

        saved = store.get("rec_001")
        assert saved is not None
        assert saved.status == RecommendationStatus.APPROVED
        assert saved.entry_price == 185.50

    def test_approve_nonexistent_raises(self, service):
        with pytest.raises(RecommendationNotFoundError):
            service.approve_recommendation("no_such_id")

    def test_approve_already_approved_raises(self, service, store):
        rec = _make_recommendation(status=RecommendationStatus.APPROVED)
        store.add(rec)

        with pytest.raises(RecommendationAlreadyDecidedError) as exc_info:
            service.approve_recommendation("rec_001")
        assert exc_info.value.status == "approved"

    def test_approve_already_rejected_raises(self, service, store):
        rec = _make_recommendation(status=RecommendationStatus.REJECTED)
        store.add(rec)

        with pytest.raises(RecommendationAlreadyDecidedError) as exc_info:
            service.approve_recommendation("rec_001")
        assert exc_info.value.status == "rejected"

    def test_approve_expired_recommendation_raises(self, service, store):
        rec = _make_recommendation(status=RecommendationStatus.EXPIRED)
        store.add(rec)

        with pytest.raises(RecommendationExpiredError):
            service.approve_recommendation("rec_001")

    def test_approve_past_60_minutes_marks_expired_and_raises(self, store, market_data):
        # Created 90 minutes before the clock time
        created_at = datetime(2024, 1, 15, 7, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        fixed_time = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        svc = ApprovalService(
            store=store,
            market_data_provider=market_data,
            clock=lambda: fixed_time,
        )

        with pytest.raises(RecommendationExpiredError):
            svc.approve_recommendation("rec_001")

        # Should have been marked as expired in the store
        saved = store.get("rec_001")
        assert saved is not None
        assert saved.status == RecommendationStatus.EXPIRED

    def test_approve_at_exactly_60_minutes_is_expired(self, store, market_data):
        # Created exactly 60 minutes before clock time
        created_at = datetime(2024, 1, 15, 7, 30, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        fixed_time = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        svc = ApprovalService(
            store=store,
            market_data_provider=market_data,
            clock=lambda: fixed_time,
        )

        with pytest.raises(RecommendationExpiredError):
            svc.approve_recommendation("rec_001")

    def test_approve_at_59_minutes_succeeds(self, store, market_data):
        # Created 59 minutes before clock time — still valid
        created_at = datetime(2024, 1, 15, 7, 31, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        fixed_time = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        svc = ApprovalService(
            store=store,
            market_data_provider=market_data,
            clock=lambda: fixed_time,
        )

        result = svc.approve_recommendation("rec_001")
        assert result.status == RecommendationStatus.APPROVED


# --- Tests: reject_recommendation ---


class TestRejectRecommendation:
    """Tests for reject_recommendation."""

    def test_reject_pending_recommendation(self, service, store):
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        result = service.reject_recommendation("rec_001")

        assert result.status == RecommendationStatus.REJECTED
        assert result.decision_at == datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        # No entry price on rejection
        assert result.entry_price is None

    def test_reject_persists_to_store(self, service, store):
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        service.reject_recommendation("rec_001")

        saved = store.get("rec_001")
        assert saved is not None
        assert saved.status == RecommendationStatus.REJECTED

    def test_reject_does_not_fetch_market_price(self, service, store, market_data):
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        service.reject_recommendation("rec_001")

        # Market data should not be called on rejection
        assert market_data.calls == []

    def test_reject_nonexistent_raises(self, service):
        with pytest.raises(RecommendationNotFoundError):
            service.reject_recommendation("no_such_id")

    def test_reject_already_approved_raises(self, service, store):
        rec = _make_recommendation(status=RecommendationStatus.APPROVED)
        store.add(rec)

        with pytest.raises(RecommendationAlreadyDecidedError):
            service.reject_recommendation("rec_001")

    def test_reject_already_rejected_raises(self, service, store):
        rec = _make_recommendation(status=RecommendationStatus.REJECTED)
        store.add(rec)

        with pytest.raises(RecommendationAlreadyDecidedError):
            service.reject_recommendation("rec_001")

    def test_reject_expired_recommendation_raises(self, service, store):
        rec = _make_recommendation(status=RecommendationStatus.EXPIRED)
        store.add(rec)

        with pytest.raises(RecommendationExpiredError):
            service.reject_recommendation("rec_001")

    def test_reject_past_60_minutes_marks_expired_and_raises(self, store, market_data):
        created_at = datetime(2024, 1, 15, 7, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        fixed_time = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        svc = ApprovalService(
            store=store,
            market_data_provider=market_data,
            clock=lambda: fixed_time,
        )

        with pytest.raises(RecommendationExpiredError):
            svc.reject_recommendation("rec_001")


# --- Tests: check_expiration ---


class TestCheckExpiration:
    """Tests for check_expiration."""

    def test_pending_not_expired(self, service, store):
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        result = service.check_expiration("rec_001")
        assert result.status == RecommendationStatus.PENDING

    def test_pending_expired_marks_expired(self, store, market_data):
        created_at = datetime(2024, 1, 15, 7, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        fixed_time = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        svc = ApprovalService(
            store=store,
            market_data_provider=market_data,
            clock=lambda: fixed_time,
        )

        result = svc.check_expiration("rec_001")
        assert result.status == RecommendationStatus.EXPIRED
        assert result.decision_at == fixed_time

    def test_already_approved_not_changed(self, service, store):
        rec = _make_recommendation(status=RecommendationStatus.APPROVED)
        rec.decision_at = datetime(2024, 1, 15, 8, 10, 0, tzinfo=timezone.utc)
        store.add(rec)

        result = service.check_expiration("rec_001")
        assert result.status == RecommendationStatus.APPROVED

    def test_already_rejected_not_changed(self, service, store):
        rec = _make_recommendation(status=RecommendationStatus.REJECTED)
        store.add(rec)

        result = service.check_expiration("rec_001")
        assert result.status == RecommendationStatus.REJECTED

    def test_already_expired_not_changed(self, service, store):
        rec = _make_recommendation(status=RecommendationStatus.EXPIRED)
        store.add(rec)

        result = service.check_expiration("rec_001")
        assert result.status == RecommendationStatus.EXPIRED

    def test_nonexistent_raises(self, service):
        with pytest.raises(RecommendationNotFoundError):
            service.check_expiration("no_such_id")

    def test_expiration_persists_to_store(self, store, market_data):
        created_at = datetime(2024, 1, 15, 7, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        fixed_time = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        svc = ApprovalService(
            store=store,
            market_data_provider=market_data,
            clock=lambda: fixed_time,
        )

        svc.check_expiration("rec_001")

        saved = store.get("rec_001")
        assert saved is not None
        assert saved.status == RecommendationStatus.EXPIRED


# --- Tests: expire_stale_recommendations ---


class TestExpireStaleRecommendations:
    """Tests for expire_stale_recommendations batch operation."""

    def test_no_pending_returns_empty(self, service, store):
        result = service.expire_stale_recommendations()
        assert result == []

    def test_pending_not_expired_returns_empty(self, service, store):
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        result = service.expire_stale_recommendations()
        assert result == []

    def test_expired_recommendations_marked(self, store, market_data):
        # Create two expired and one fresh recommendation
        old_time = datetime(2024, 1, 15, 6, 0, 0, tzinfo=timezone.utc)
        fresh_time = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)

        rec1 = _make_recommendation(recommendation_id="rec_old_1", created_at=old_time)
        rec2 = _make_recommendation(
            recommendation_id="rec_old_2", ticker="MSFT", created_at=old_time
        )
        rec3 = _make_recommendation(
            recommendation_id="rec_fresh", ticker="VWRL.L", created_at=fresh_time
        )
        store.add(rec1)
        store.add(rec2)
        store.add(rec3)

        fixed_time = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        svc = ApprovalService(
            store=store,
            market_data_provider=market_data,
            clock=lambda: fixed_time,
        )

        expired = svc.expire_stale_recommendations()

        assert len(expired) == 2
        expired_ids = {r.recommendation_id for r in expired}
        assert "rec_old_1" in expired_ids
        assert "rec_old_2" in expired_ids

        # Fresh one should still be pending
        fresh = store.get("rec_fresh")
        assert fresh is not None
        assert fresh.status == RecommendationStatus.PENDING

    def test_non_pending_not_affected(self, store, market_data):
        old_time = datetime(2024, 1, 15, 6, 0, 0, tzinfo=timezone.utc)

        rec_approved = _make_recommendation(
            recommendation_id="rec_approved", created_at=old_time
        )
        rec_approved.status = RecommendationStatus.APPROVED
        store.add(rec_approved)

        fixed_time = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        svc = ApprovalService(
            store=store,
            market_data_provider=market_data,
            clock=lambda: fixed_time,
        )

        expired = svc.expire_stale_recommendations()
        assert expired == []


# --- Tests: Integration scenarios ---


class TestIntegration:
    """Integration tests combining multiple operations."""

    def test_full_approval_workflow(self, store, market_data):
        """Simulate: create → check not expired → approve."""
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        # At 8:20, check expiration (not expired yet)
        clock_820 = lambda: datetime(2024, 1, 15, 8, 20, 0, tzinfo=timezone.utc)
        svc = ApprovalService(store=store, market_data_provider=market_data, clock=clock_820)

        result = svc.check_expiration("rec_001")
        assert result.status == RecommendationStatus.PENDING

        # At 8:25, approve
        clock_825 = lambda: datetime(2024, 1, 15, 8, 25, 0, tzinfo=timezone.utc)
        svc = ApprovalService(store=store, market_data_provider=market_data, clock=clock_825)

        result = svc.approve_recommendation("rec_001")
        assert result.status == RecommendationStatus.APPROVED
        assert result.entry_price == 185.50

    def test_full_rejection_workflow(self, store, market_data):
        """Simulate: create → reject → cannot approve after."""
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        clock = lambda: datetime(2024, 1, 15, 8, 10, 0, tzinfo=timezone.utc)
        svc = ApprovalService(store=store, market_data_provider=market_data, clock=clock)

        result = svc.reject_recommendation("rec_001")
        assert result.status == RecommendationStatus.REJECTED

        # Cannot approve after rejection
        with pytest.raises(RecommendationAlreadyDecidedError):
            svc.approve_recommendation("rec_001")

    def test_expiration_prevents_approval(self, store, market_data):
        """Simulate: create → wait 61 minutes → cannot approve."""
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        # 61 minutes later
        clock = lambda: datetime(2024, 1, 15, 9, 1, 0, tzinfo=timezone.utc)
        svc = ApprovalService(store=store, market_data_provider=market_data, clock=clock)

        with pytest.raises(RecommendationExpiredError):
            svc.approve_recommendation("rec_001")

        # Verify it's stored as expired
        saved = store.get("rec_001")
        assert saved is not None
        assert saved.status == RecommendationStatus.EXPIRED

    def test_never_submits_without_approval(self, store, market_data):
        """Verify that market data is only called during approve, not reject."""
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        clock = lambda: datetime(2024, 1, 15, 8, 10, 0, tzinfo=timezone.utc)
        svc = ApprovalService(store=store, market_data_provider=market_data, clock=clock)

        # Reject — no market price call
        svc.reject_recommendation("rec_001")
        assert market_data.calls == []

    def test_presentation_fields_preserved_on_approval(self, store, market_data):
        """Verify that ticker, action, quantity, estimated cost are accessible."""
        created_at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        rec = _make_recommendation(created_at=created_at)
        store.add(rec)

        clock = lambda: datetime(2024, 1, 15, 8, 10, 0, tzinfo=timezone.utc)
        svc = ApprovalService(store=store, market_data_provider=market_data, clock=clock)

        result = svc.approve_recommendation("rec_001")

        # Presentation fields (Requirement 5.1)
        assert result.ticker == "AAPL"
        assert result.action == Action.BUY
        assert result.quantity == 0.0285
        assert result.suggested_allocation_gbp == 5.0
