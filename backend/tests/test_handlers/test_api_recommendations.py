"""Unit tests for the api-recommendations Lambda handler.

Tests cover:
- Successful query with default parameters
- Status filtering (pending, approved, rejected, expired)
- Limit parameter parsing and clamping
- Pagination with next_token
- Descending sort by created_at
- Error responses (unauthorized, invalid params, DynamoDB errors)
- Retry logic for transient errors
"""

import base64
import json
import os
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

# Set environment variables before importing the handler
os.environ.setdefault("RECOMMENDATIONS_TABLE", "Recommendations")
os.environ.setdefault("RECOMMENDATIONS_INDEX", "UserRecommendationsIndex")


from src.handlers.api_recommendations import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    VALID_STATUSES,
    _decode_next_token,
    _encode_next_token,
    _format_recommendation,
    _get_user_id,
    _parse_limit,
    handler,
)


# --- Test Helpers ---


def _make_event(
    user_id: str = "test-user-123",
    status: str | None = None,
    limit: str | None = None,
    next_token: str | None = None,
    authenticated: bool = True,
) -> dict:
    """Create a mock API Gateway proxy event."""
    event: dict = {
        "httpMethod": "GET",
        "path": "/recommendations",
        "queryStringParameters": {},
        "pathParameters": None,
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

    params = {}
    if status is not None:
        params["status"] = status
    if limit is not None:
        params["limit"] = limit
    if next_token is not None:
        params["next_token"] = next_token

    event["queryStringParameters"] = params if params else None

    return event


def _make_dynamodb_item(
    recommendation_id: str = "01HX001",
    ticker: str = "AAPL",
    action: str = "BUY",
    conviction_score: int = 78,
    suggested_allocation_gbp: float = 3.50,
    quantity: float = 0.0201,
    holding_period_months: int = 18,
    thesis: str = "Strong revenue growth...",
    risks: list | None = None,
    status: str = "pending",
    created_at: str = "2024-01-15T08:05:00Z",
    expires_at: int | None = 1705308300,
    user_id: str = "test-user-123",
) -> dict:
    """Create a mock DynamoDB item."""
    if risks is None:
        risks = ["Valuation above sector median", "China revenue exposure"]

    return {
        "recommendation_id": recommendation_id,
        "user_id": user_id,
        "ticker": ticker,
        "action": action,
        "conviction_score": Decimal(str(conviction_score)),
        "suggested_allocation_gbp": Decimal(str(suggested_allocation_gbp)),
        "quantity": Decimal(str(quantity)),
        "holding_period_months": Decimal(str(holding_period_months)),
        "thesis": thesis,
        "risks": risks,
        "status": status,
        "created_at": created_at,
        "expires_at": Decimal(str(expires_at)) if expires_at else None,
    }


def _parse_response_body(response: dict) -> dict:
    """Parse the JSON body from an API Gateway response."""
    return json.loads(response["body"])


# --- Tests: Token Encoding/Decoding ---


class TestTokenEncoding:
    """Tests for pagination token encode/decode."""

    def test_encode_and_decode_roundtrip(self):
        key = {"user_id": "user123", "created_at": "2024-01-15T08:05:00Z"}
        token = _encode_next_token(key)
        decoded = _decode_next_token(token)
        assert decoded == key

    def test_decode_none_returns_none(self):
        assert _decode_next_token(None) is None

    def test_decode_empty_string_returns_none(self):
        assert _decode_next_token("") is None

    def test_decode_invalid_token_returns_none(self):
        assert _decode_next_token("not-valid-base64!!!") is None

    def test_decode_non_json_returns_none(self):
        token = base64.urlsafe_b64encode(b"not json").decode("utf-8")
        assert _decode_next_token(token) is None


# --- Tests: Limit Parsing ---


class TestParseLimits:
    """Tests for limit query parameter parsing."""

    def test_default_when_none(self):
        assert _parse_limit(None) == DEFAULT_LIMIT

    def test_valid_integer(self):
        assert _parse_limit("10") == 10

    def test_clamped_to_max(self):
        assert _parse_limit("200") == MAX_LIMIT

    def test_clamped_to_min(self):
        assert _parse_limit("0") == 1
        assert _parse_limit("-5") == 1

    def test_non_numeric_returns_default(self):
        assert _parse_limit("abc") == DEFAULT_LIMIT

    def test_float_string_returns_default(self):
        assert _parse_limit("10.5") == DEFAULT_LIMIT


# --- Tests: Format Recommendation ---


class TestFormatRecommendation:
    """Tests for formatting DynamoDB items into API response shape."""

    def test_full_item(self):
        item = _make_dynamodb_item()
        result = _format_recommendation(item)

        assert result["recommendation_id"] == "01HX001"
        assert result["ticker"] == "AAPL"
        assert result["action"] == "BUY"
        assert result["conviction_score"] == 78
        assert result["suggested_allocation_gbp"] == 3.50
        assert result["quantity"] == 0.0201
        assert result["holding_period_months"] == 18
        assert result["thesis"] == "Strong revenue growth..."
        assert result["risks"] == ["Valuation above sector median", "China revenue exposure"]
        assert result["status"] == "pending"
        assert result["created_at"] == "2024-01-15T08:05:00Z"
        assert result["expires_at"] == Decimal("1705308300")

    def test_missing_fields_default_gracefully(self):
        item = {"recommendation_id": "rec_001"}
        result = _format_recommendation(item)

        assert result["recommendation_id"] == "rec_001"
        assert result["ticker"] == ""
        assert result["conviction_score"] == 0
        assert result["suggested_allocation_gbp"] == 0.0
        assert result["risks"] == []

    def test_none_expires_at(self):
        item = _make_dynamodb_item(expires_at=None)
        result = _format_recommendation(item)
        assert result["expires_at"] is None


# --- Tests: Handler ---


class TestHandlerSuccess:
    """Tests for successful handler invocations."""

    @patch("src.handlers.api_recommendations._get_table")
    def test_returns_recommendations(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {
            "Items": [
                _make_dynamodb_item(recommendation_id="rec_1", created_at="2024-01-15T09:00:00Z"),
                _make_dynamodb_item(recommendation_id="rec_2", created_at="2024-01-15T08:00:00Z"),
            ],
        }

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 200
        body = _parse_response_body(response)
        assert len(body["recommendations"]) == 2
        assert body["recommendations"][0]["recommendation_id"] == "rec_1"
        assert body["recommendations"][1]["recommendation_id"] == "rec_2"
        assert body["next_token"] is None

    @patch("src.handlers.api_recommendations._get_table")
    def test_returns_empty_list_when_no_results(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 200
        body = _parse_response_body(response)
        assert body["recommendations"] == []
        assert body["next_token"] is None

    @patch("src.handlers.api_recommendations._get_table")
    def test_query_uses_descending_sort(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event()
        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["ScanIndexForward"] is False

    @patch("src.handlers.api_recommendations._get_table")
    def test_query_uses_correct_index(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event()
        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["IndexName"] == "UserRecommendationsIndex"


class TestHandlerStatusFilter:
    """Tests for status filter parameter."""

    @patch("src.handlers.api_recommendations._get_table")
    def test_valid_status_filter_applied(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event(status="pending")
        response = handler(event, None)

        assert response["statusCode"] == 200
        call_kwargs = mock_table.query.call_args[1]
        assert "FilterExpression" in call_kwargs

    @patch("src.handlers.api_recommendations._get_table")
    def test_no_status_filter_when_not_provided(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 200
        call_kwargs = mock_table.query.call_args[1]
        assert "FilterExpression" not in call_kwargs

    def test_invalid_status_returns_400(self):
        event = _make_event(status="invalid_status")
        response = handler(event, None)

        assert response["statusCode"] == 400
        body = _parse_response_body(response)
        assert body["error"] == "INVALID_PARAMETER"
        assert "status" in body["message"].lower()


class TestHandlerPagination:
    """Tests for pagination behavior."""

    @patch("src.handlers.api_recommendations._get_table")
    def test_returns_next_token_when_more_results(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        last_key = {"user_id": "test-user-123", "created_at": "2024-01-15T08:00:00Z"}
        mock_table.query.return_value = {
            "Items": [_make_dynamodb_item()],
            "LastEvaluatedKey": last_key,
        }

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 200
        body = _parse_response_body(response)
        assert body["next_token"] is not None
        # Verify token can be decoded back
        decoded = _decode_next_token(body["next_token"])
        assert decoded == last_key

    @patch("src.handlers.api_recommendations._get_table")
    def test_uses_next_token_as_start_key(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        start_key = {"user_id": "test-user-123", "created_at": "2024-01-15T08:00:00Z"}
        token = _encode_next_token(start_key)

        event = _make_event(next_token=token)
        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["ExclusiveStartKey"] == start_key

    @patch("src.handlers.api_recommendations._get_table")
    def test_invalid_next_token_ignored(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event(next_token="invalid-token!!!")
        response = handler(event, None)

        # Should succeed without ExclusiveStartKey
        assert response["statusCode"] == 200
        call_kwargs = mock_table.query.call_args[1]
        assert "ExclusiveStartKey" not in call_kwargs


class TestHandlerLimit:
    """Tests for limit parameter handling."""

    @patch("src.handlers.api_recommendations._get_table")
    def test_default_limit_applied(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event()
        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["Limit"] == DEFAULT_LIMIT

    @patch("src.handlers.api_recommendations._get_table")
    def test_custom_limit_applied(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event(limit="5")
        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["Limit"] == 5

    @patch("src.handlers.api_recommendations._get_table")
    def test_limit_clamped_to_max(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event(limit="500")
        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["Limit"] == MAX_LIMIT


class TestHandlerErrors:
    """Tests for error handling."""

    def test_unauthenticated_returns_401(self):
        event = _make_event(authenticated=False)
        response = handler(event, None)

        assert response["statusCode"] == 401
        body = _parse_response_body(response)
        assert body["error"] == "UNAUTHORIZED"

    @patch("src.handlers.api_recommendations._get_table")
    def test_dynamodb_error_returns_500(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        from botocore.exceptions import ClientError

        mock_table.query.side_effect = ClientError(
            {"Error": {"Code": "ValidationException", "Message": "Bad request"}},
            "Query",
        )

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 500
        body = _parse_response_body(response)
        assert body["error"] == "INTERNAL_ERROR"

    @patch("src.handlers.api_recommendations._get_table")
    def test_unexpected_error_returns_500(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.side_effect = RuntimeError("Something went wrong")

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 500
        body = _parse_response_body(response)
        assert body["error"] == "INTERNAL_ERROR"


class TestHandlerRetry:
    """Tests for exponential backoff retry on transient errors."""

    @patch("src.handlers.api_recommendations.with_retry")
    @patch("src.handlers.api_recommendations._get_table")
    def test_retry_called_for_query(self, mock_get_table, mock_retry):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_retry.return_value = {"Items": []}

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 200
        mock_retry.assert_called_once()


class TestHandlerResponseFormat:
    """Tests that response matches the API specification."""

    @patch("src.handlers.api_recommendations._get_table")
    def test_response_contains_required_fields(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {
            "Items": [_make_dynamodb_item()],
        }

        event = _make_event()
        response = handler(event, None)

        assert response["statusCode"] == 200
        body = _parse_response_body(response)

        # Top-level fields
        assert "recommendations" in body
        assert "next_token" in body

        # Recommendation fields
        rec = body["recommendations"][0]
        expected_fields = [
            "recommendation_id",
            "ticker",
            "action",
            "conviction_score",
            "suggested_allocation_gbp",
            "quantity",
            "holding_period_months",
            "thesis",
            "risks",
            "status",
            "created_at",
            "expires_at",
        ]
        for field in expected_fields:
            assert field in rec, f"Missing field: {field}"

    @patch("src.handlers.api_recommendations._get_table")
    def test_cors_headers_present(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": []}

        event = _make_event()
        response = handler(event, None)

        assert "Access-Control-Allow-Origin" in response["headers"]
        assert "Content-Type" in response["headers"]
        assert response["headers"]["Content-Type"] == "application/json"
