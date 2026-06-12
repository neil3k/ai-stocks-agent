"""Unit tests for the api-approve Lambda handler.

Tests cover:
- Successful approval with order submission (200)
- 404 for non-existent recommendation ID
- 409 Conflict for ambiguous order state
- 409 Conflict for already decided recommendations
- 410 Gone for expired recommendations
- 401 for unauthenticated requests
- 400 for missing path parameter
- 500 for DynamoDB errors and order failures
- Response format validation (CORS headers, JSON body)
- Integration with ApprovalService and BrokerClient

Requirements: 18.5, 18.11
"""

import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

# Set environment variables before importing the handler
os.environ.setdefault("RECOMMENDATIONS_TABLE", "Recommendations")
os.environ.setdefault("TRADING212_API_KEY", "test-api-key")
os.environ.setdefault("TRADING212_ENVIRONMENT", "demo")


from handlers.api_approve import (
    DynamoDBRecommendationStore,
    LiveMarketDataProvider,
    _get_user_id,
    _is_ambiguous_error,
    _item_to_recommendation,
    _recommendation_to_item,
    _submit_order_via_broker,
    handler,
)
from models.recommendation import Recommendation, RecommendationStatus, OrderStatus
from models.trading import OrderResult


# --- Test Helpers ---


def _make_event(
    recommendation_id: str = "01HX001",
    user_id: str = "test-user-123",
    authenticated: bool = True,
    include_path_params: bool = True,
) -> dict:
    """Create a mock API Gateway proxy event for POST /recommendations/{id}/approve."""
    event: dict = {
        "httpMethod": "POST",
        "path": f"/recommendations/{recommendation_id}/approve",
        "queryStringParameters": None,
        "pathParameters": {"id": recommendation_id} if include_path_params else None,
        "body": None,
        "requestContext": {},
    }

    if authenticated:
        event["requestContext"] = {
            "authorizer": {
                "claims": {
                    "sub": user_id,
                }
            }
        }

    return event


def _make_dynamodb_item(
    recommendation_id: str = "01HX001",
    ticker: str = "AAPL",
    trading212_ticker: str = "AAPL_US_EQ",
    action: str = "BUY",
    conviction_score: int = 78,
    suggested_allocation_gbp: float = 3.50,
    quantity: float = 0.0201,
    holding_period_months: int = 18,
    thesis: str = "Strong revenue growth...",
    risks: list | None = None,
    status: str = "pending",
    created_at: str | None = None,
    user_id: str = "test-user-123",
    decision_at: str | None = None,
    expires_at: int | None = None,
    order_status: str = "not_submitted",
) -> dict:
    """Create a mock DynamoDB item for a recommendation."""
    if risks is None:
        risks = ["Valuation above sector median", "China revenue exposure"]

    if created_at is None:
        # Default to recent time (within 60-minute expiration window)
        now = datetime.now(timezone.utc)
        created_at = now.isoformat()

    if expires_at is None:
        # Default to 60 min from created_at
        created_dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        expires_at = int((created_dt + timedelta(minutes=60)).timestamp())

    item = {
        "recommendation_id": recommendation_id,
        "user_id": user_id,
        "ticker": ticker,
        "trading212_ticker": trading212_ticker,
        "action": action,
        "conviction_score": Decimal(str(conviction_score)),
        "suggested_allocation_gbp": Decimal(str(suggested_allocation_gbp)),
        "quantity": Decimal(str(quantity)),
        "holding_period_months": Decimal(str(holding_period_months)),
        "thesis": thesis,
        "risks": risks,
        "sub_scores": {},
        "status": status,
        "created_at": created_at,
        "order_status": order_status,
        "risk_violations": [],
        "ai_generated": True,
        "expires_at": Decimal(str(expires_at)),
    }

    if decision_at:
        item["decision_at"] = decision_at

    return item


def _parse_response_body(response: dict) -> dict:
    """Parse the JSON body from an API Gateway response."""
    return json.loads(response["body"])


def _mock_order_result_success(fill_price: float = 185.52) -> OrderResult:
    """Create a successful OrderResult."""
    return OrderResult(
        order_id="order-123",
        status="submitted",
        fill_price=fill_price,
        filled_quantity=0.0201,
    )


def _mock_order_result_ambiguous() -> OrderResult:
    """Create an ambiguous OrderResult."""
    return OrderResult(
        status="ambiguous",
        error_message="Order submission result unclear.",
    )


# --- Tests: Handler Success ---


class TestHandlerSuccess:
    """Tests for successful approval and order submission."""

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_approves_pending_recommendation_and_submits_order(
        self, mock_get_table, mock_submit_order
    ):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        # Mock get_item to return a pending recommendation
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        # Mock put_item (save) to succeed
        mock_table.put_item.return_value = {}

        # Mock successful order submission
        mock_submit_order.return_value = _mock_order_result_success(fill_price=185.52)

        event = _make_event(recommendation_id="01HX001")

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        assert response["statusCode"] == 200
        body = _parse_response_body(response)
        assert body["recommendation_id"] == "01HX001"
        assert body["status"] == "approved"
        assert body["order_status"] == "submitted"
        assert body["decision_at"] is not None

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_response_contains_entry_price_and_fill_price(
        self, mock_get_table, mock_submit_order
    ):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}

        mock_submit_order.return_value = _mock_order_result_success(fill_price=185.52)

        event = _make_event()

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        assert response["statusCode"] == 200
        body = _parse_response_body(response)
        assert body["entry_price"] == 185.50
        assert body["fill_price"] == 185.52

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_response_contains_all_required_fields(
        self, mock_get_table, mock_submit_order
    ):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}

        mock_submit_order.return_value = _mock_order_result_success()

        event = _make_event()

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        assert response["statusCode"] == 200
        body = _parse_response_body(response)

        # Verify all required response fields per design doc
        assert "recommendation_id" in body
        assert "status" in body
        assert "decision_at" in body
        assert "order_status" in body
        assert "entry_price" in body
        assert "fill_price" in body

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_decision_at_is_valid_iso_timestamp(
        self, mock_get_table, mock_submit_order
    ):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}

        mock_submit_order.return_value = _mock_order_result_success()

        event = _make_event()

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        body = _parse_response_body(response)
        # Should be a parseable ISO 8601 timestamp
        decision_at = datetime.fromisoformat(body["decision_at"].replace("Z", "+00:00"))
        assert decision_at is not None

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_saves_approved_status_to_dynamodb(
        self, mock_get_table, mock_submit_order
    ):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}

        mock_submit_order.return_value = _mock_order_result_success()

        event = _make_event()

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            handler(event, None)

        # Verify put_item was called with approved status
        assert mock_table.put_item.called
        # The first call is from approve_recommendation, second from saving order_status
        calls = mock_table.put_item.call_args_list
        # The last call should have the submitted order_status
        last_saved_item = calls[-1][1]["Item"]
        assert last_saved_item["status"] == "approved"
        assert last_saved_item["order_status"] == "submitted"


# --- Tests: 404 Not Found ---


class TestHandlerNotFound:
    """Tests for 404 when recommendation does not exist."""

    @patch("handlers.api_approve._get_table")
    def test_returns_404_for_nonexistent_recommendation(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {}  # No Item key

        event = _make_event(recommendation_id="nonexistent-id")
        response = handler(event, None)

        assert response["statusCode"] == 404
        body = _parse_response_body(response)
        assert body["error"] == "NOT_FOUND"
        assert "nonexistent-id" in body["message"]

    @patch("handlers.api_approve._get_table")
    def test_404_response_includes_recommendation_id_in_message(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {}

        event = _make_event(recommendation_id="01HX-MISSING")
        response = handler(event, None)

        assert response["statusCode"] == 404
        body = _parse_response_body(response)
        assert "01HX-MISSING" in body["message"]


# --- Tests: 409 Conflict - Ambiguous Order ---


class TestHandlerAmbiguousOrder:
    """Tests for 409 when order state is ambiguous."""

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_returns_409_for_ambiguous_order_result(
        self, mock_get_table, mock_submit_order
    ):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}

        # Mock ambiguous order result
        mock_submit_order.return_value = _mock_order_result_ambiguous()

        event = _make_event(recommendation_id="01HX001")

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        assert response["statusCode"] == 409
        body = _parse_response_body(response)
        assert body["error"] == "ORDER_AMBIGUOUS"
        assert "recommendation_id" in body
        assert body["recommendation_id"] == "01HX001"
        assert "message" in body

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_returns_409_for_ambiguous_exception(
        self, mock_get_table, mock_submit_order
    ):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}

        # Simulate AmbiguousOrderError exception
        class AmbiguousOrderError(Exception):
            pass

        mock_submit_order.side_effect = AmbiguousOrderError("Timeout during order submission")

        event = _make_event(recommendation_id="01HX001")

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        assert response["statusCode"] == 409
        body = _parse_response_body(response)
        assert body["error"] == "ORDER_AMBIGUOUS"

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_ambiguous_response_contains_required_fields(
        self, mock_get_table, mock_submit_order
    ):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}

        mock_submit_order.return_value = _mock_order_result_ambiguous()

        event = _make_event(recommendation_id="01HX001")

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        assert response["statusCode"] == 409
        body = _parse_response_body(response)
        # Verify required fields per design doc
        assert "error" in body
        assert "message" in body
        assert "recommendation_id" in body


# --- Tests: 409 Conflict - Already Decided ---


class TestHandlerAlreadyDecided:
    """Tests for 409 when recommendation already approved/rejected."""

    @patch("handlers.api_approve._get_table")
    def test_returns_409_for_already_approved(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(
                status="approved",
                decision_at="2024-01-15T08:30:00+00:00",
            )
        }

        event = _make_event(recommendation_id="01HX001")
        response = handler(event, None)

        assert response["statusCode"] == 409
        body = _parse_response_body(response)
        assert body["error"] == "CONFLICT"
        assert "already been approved" in body["message"]

    @patch("handlers.api_approve._get_table")
    def test_returns_409_for_already_rejected(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(
                status="rejected",
                decision_at="2024-01-15T08:30:00+00:00",
            )
        }

        event = _make_event(recommendation_id="01HX001")
        response = handler(event, None)

        assert response["statusCode"] == 409
        body = _parse_response_body(response)
        assert body["error"] == "CONFLICT"
        assert "already been rejected" in body["message"]


# --- Tests: 410 Gone (Expired) ---


class TestHandlerExpired:
    """Tests for 410 when recommendation has expired."""

    @patch("handlers.api_approve._get_table")
    def test_returns_410_for_expired_recommendation(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        # Create a recommendation that was created >60 minutes ago
        old_time = (datetime.now(timezone.utc) - timedelta(minutes=120)).isoformat()
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(
                status="pending",
                created_at=old_time,
            )
        }
        mock_table.put_item.return_value = {}

        event = _make_event(recommendation_id="01HX001")
        response = handler(event, None)

        assert response["statusCode"] == 410
        body = _parse_response_body(response)
        assert body["error"] == "GONE"
        assert "expired" in body["message"]

    @patch("handlers.api_approve._get_table")
    def test_returns_410_for_already_expired_status(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(
                status="expired",
                decision_at="2024-01-15T09:05:00+00:00",
            )
        }

        event = _make_event(recommendation_id="01HX001")
        response = handler(event, None)

        assert response["statusCode"] == 410
        body = _parse_response_body(response)
        assert body["error"] == "GONE"


# --- Tests: Authentication ---


class TestHandlerAuthentication:
    """Tests for authentication handling."""

    def test_returns_401_for_unauthenticated_request(self):
        event = _make_event(authenticated=False)
        response = handler(event, None)

        assert response["statusCode"] == 401
        body = _parse_response_body(response)
        assert body["error"] == "UNAUTHORIZED"

    def test_returns_401_for_missing_claims(self):
        event = _make_event()
        # Remove claims from authorizer
        event["requestContext"]["authorizer"] = {}
        response = handler(event, None)

        assert response["statusCode"] == 401
        body = _parse_response_body(response)
        assert body["error"] == "UNAUTHORIZED"


# --- Tests: Invalid Parameters ---


class TestHandlerInvalidParams:
    """Tests for missing/invalid path parameters."""

    def test_returns_400_for_missing_path_params(self):
        event = _make_event(include_path_params=False)
        response = handler(event, None)

        assert response["statusCode"] == 400
        body = _parse_response_body(response)
        assert body["error"] == "INVALID_REQUEST"


# --- Tests: DynamoDB Errors and Order Failures ---


class TestHandlerErrors:
    """Tests for error handling (DynamoDB, order failures)."""

    @patch("handlers.api_approve._get_table")
    def test_returns_500_on_dynamodb_client_error(self, mock_get_table):
        from botocore.exceptions import ClientError

        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        mock_table.get_item.side_effect = ClientError(
            {"Error": {"Code": "InternalServerError", "Message": "Service unavailable"}},
            "GetItem",
        )

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 500
        body = _parse_response_body(response)
        assert body["error"] == "INTERNAL_ERROR"

    @patch("handlers.api_approve._get_table")
    def test_returns_500_on_unexpected_exception(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.side_effect = RuntimeError("Unexpected failure")

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 500
        body = _parse_response_body(response)
        assert body["error"] == "INTERNAL_ERROR"

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_returns_500_on_non_ambiguous_order_failure(
        self, mock_get_table, mock_submit_order
    ):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}

        # Non-ambiguous order failure
        mock_submit_order.side_effect = ValueError("Invalid order format")

        event = _make_event()

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        assert response["statusCode"] == 500
        body = _parse_response_body(response)
        assert body["error"] == "ORDER_FAILED"


# --- Tests: Response Format ---


class TestHandlerResponseFormat:
    """Tests for correct response formatting."""

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_cors_headers_present_on_success(self, mock_get_table, mock_submit_order):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}
        mock_submit_order.return_value = _mock_order_result_success()

        event = _make_event()

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        assert "Access-Control-Allow-Origin" in response["headers"]
        assert "Content-Type" in response["headers"]
        assert response["headers"]["Content-Type"] == "application/json"

    @patch("handlers.api_approve._get_table")
    def test_cors_headers_present_on_error(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {}  # Not found

        event = _make_event()
        response = handler(event, None)

        assert "Access-Control-Allow-Origin" in response["headers"]
        assert response["headers"]["Content-Type"] == "application/json"

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_response_body_is_valid_json(self, mock_get_table, mock_submit_order):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": _make_dynamodb_item(status="pending")
        }
        mock_table.put_item.return_value = {}
        mock_submit_order.return_value = _mock_order_result_success()

        event = _make_event()

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        # Should not raise
        body = json.loads(response["body"])
        assert isinstance(body, dict)


# --- Tests: _get_user_id ---


class TestGetUserId:
    """Tests for user ID extraction."""

    def test_extracts_user_id_from_claims(self):
        event = {
            "requestContext": {
                "authorizer": {"claims": {"sub": "user-abc-123"}}
            }
        }
        assert _get_user_id(event) == "user-abc-123"

    def test_returns_none_for_missing_authorizer(self):
        event = {"requestContext": {}}
        assert _get_user_id(event) is None

    def test_returns_none_for_missing_claims(self):
        event = {"requestContext": {"authorizer": {}}}
        assert _get_user_id(event) is None

    def test_returns_none_for_missing_sub(self):
        event = {"requestContext": {"authorizer": {"claims": {}}}}
        assert _get_user_id(event) is None


# --- Tests: _is_ambiguous_error ---


class TestIsAmbiguousError:
    """Tests for ambiguous error detection."""

    def test_detects_ambiguous_order_error_by_class_name(self):
        class AmbiguousOrderError(Exception):
            pass

        assert _is_ambiguous_error(AmbiguousOrderError("test")) is True

    def test_detects_ambiguous_keyword_in_message(self):
        assert _is_ambiguous_error(Exception("ambiguous state detected")) is True

    def test_detects_timeout_keyword_in_message(self):
        assert _is_ambiguous_error(Exception("connection timeout occurred")) is True

    def test_does_not_flag_regular_errors(self):
        assert _is_ambiguous_error(ValueError("invalid value")) is False

    def test_does_not_flag_generic_exception(self):
        assert _is_ambiguous_error(Exception("something went wrong")) is False


# --- Tests: Retry Logic ---


class TestHandlerRetryLogic:
    """Tests for retry on transient DynamoDB errors."""

    @patch("handlers.api_approve._submit_order_via_broker")
    @patch("handlers.api_approve._get_table")
    def test_retries_on_transient_get_item_error(self, mock_get_table, mock_submit_order):
        """Verifies that transient DynamoDB errors trigger retry and succeed on retry."""
        from botocore.exceptions import ClientError

        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        # First call raises throttling, second succeeds
        throttle_error = ClientError(
            {"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "Rate exceeded"}},
            "GetItem",
        )
        mock_table.get_item.side_effect = [
            throttle_error,
            {"Item": _make_dynamodb_item(status="pending")},
        ]
        mock_table.put_item.return_value = {}
        mock_submit_order.return_value = _mock_order_result_success()

        event = _make_event()

        with patch("handlers.api_approve.LiveMarketDataProvider.get_current_price", return_value=185.50):
            response = handler(event, None)

        # Should succeed after retry
        assert response["statusCode"] == 200
        assert mock_table.get_item.call_count == 2
