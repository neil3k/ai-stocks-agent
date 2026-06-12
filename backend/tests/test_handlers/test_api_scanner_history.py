"""Unit tests for the api_scanner_history Lambda handler.

Tests that:
- Addition records include ai_rationale in JSON response (string or null)
- Removal records omit ai_rationale from JSON response
- Handler returns correct status codes and structure

Requirements: 4.1, 4.2, 4.3
"""

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from src.handlers.api_scanner_history import format_history_record, handler
from src.models.scanner import (
    DiscoveryRecord,
    HistoryAction,
    PaginatedHistory,
)


# --- Fixtures ---


@pytest.fixture
def api_event():
    """Create a minimal API Gateway event with Cognito authorizer context."""
    return {
        "httpMethod": "GET",
        "path": "/scanner/history",
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": "test-user-123",
                    "email": "test@example.com",
                }
            }
        },
        "queryStringParameters": None,
        "headers": {"Authorization": "Bearer fake-token"},
        "body": None,
    }


@pytest.fixture
def api_event_no_auth():
    """Create an API Gateway event without authorizer context."""
    return {
        "httpMethod": "GET",
        "path": "/scanner/history",
        "requestContext": {},
        "queryStringParameters": None,
        "headers": {},
        "body": None,
    }


@pytest.fixture
def addition_record_with_rationale():
    """An addition record with a non-null ai_rationale."""
    return DiscoveryRecord(
        record_id="0001700000000-abc123def456",
        user_id="test-user-123",
        ticker="MSFT",
        action=HistoryAction.ADDED,
        timestamp=datetime(2024, 1, 15, 8, 5, 0, tzinfo=timezone.utc),
        conviction_score=75,
        criteria_met=["market_cap", "volume", "price_movement"],
        reason="scanner-add",
        ai_rationale="MSFT was flagged due to its substantial market capitalisation exceeding the threshold. The stock has strong daily volume and recent price movement.",
        expires_at=1710000000,
    )


@pytest.fixture
def addition_record_with_null_rationale():
    """An addition record where ai_rationale is null (Bedrock failed)."""
    return DiscoveryRecord(
        record_id="0001700000001-def456abc789",
        user_id="test-user-123",
        ticker="AAPL",
        action=HistoryAction.ADDED,
        timestamp=datetime(2024, 1, 15, 9, 0, 0, tzinfo=timezone.utc),
        conviction_score=80,
        criteria_met=["market_cap", "volume"],
        reason="scanner-add",
        ai_rationale=None,
        expires_at=1710000000,
    )


@pytest.fixture
def removal_record():
    """A removal record (should never include ai_rationale)."""
    return DiscoveryRecord(
        record_id="0001700000002-ghi789jkl012",
        user_id="test-user-123",
        ticker="TSLA",
        action=HistoryAction.REMOVED,
        timestamp=datetime(2024, 1, 14, 15, 2, 0, tzinfo=timezone.utc),
        conviction_score=35,
        consecutive_count=5,
        reason="auto-removal",
        ai_rationale=None,
        expires_at=1710000000,
    )


# --- Tests for format_history_record ---


class TestFormatHistoryRecord:
    """Tests for the format_history_record helper function."""

    def test_addition_record_includes_ai_rationale_string(
        self, addition_record_with_rationale
    ):
        """Addition record with non-null ai_rationale includes it in output."""
        result = format_history_record(addition_record_with_rationale)

        assert "ai_rationale" in result
        assert result["ai_rationale"] == (
            "MSFT was flagged due to its substantial market capitalisation "
            "exceeding the threshold. The stock has strong daily volume and "
            "recent price movement."
        )
        assert result["action"] == "added"
        assert result["ticker"] == "MSFT"

    def test_addition_record_includes_ai_rationale_null(
        self, addition_record_with_null_rationale
    ):
        """Addition record with null ai_rationale includes ai_rationale: null."""
        result = format_history_record(addition_record_with_null_rationale)

        assert "ai_rationale" in result
        assert result["ai_rationale"] is None
        assert result["action"] == "added"
        assert result["ticker"] == "AAPL"

    def test_removal_record_omits_ai_rationale(self, removal_record):
        """Removal record does NOT have ai_rationale key at all."""
        result = format_history_record(removal_record)

        assert "ai_rationale" not in result
        assert result["action"] == "removed"
        assert result["ticker"] == "TSLA"

    def test_addition_record_includes_criteria_met(
        self, addition_record_with_rationale
    ):
        """Addition record includes criteria_met list."""
        result = format_history_record(addition_record_with_rationale)

        assert result["criteria_met"] == ["market_cap", "volume", "price_movement"]

    def test_removal_record_includes_consecutive_count(self, removal_record):
        """Removal record includes consecutive_count when present."""
        result = format_history_record(removal_record)

        assert result["consecutive_count"] == 5
        assert result["reason"] == "auto-removal"

    def test_addition_record_includes_all_expected_fields(
        self, addition_record_with_rationale
    ):
        """Addition record output includes all expected fields."""
        result = format_history_record(addition_record_with_rationale)

        assert result["record_id"] == "0001700000000-abc123def456"
        assert result["ticker"] == "MSFT"
        assert result["action"] == "added"
        assert "timestamp" in result
        assert result["conviction_score"] == 75
        assert result["criteria_met"] == ["market_cap", "volume", "price_movement"]
        assert result["reason"] == "scanner-add"
        assert "ai_rationale" in result


# --- Tests for handler ---


class TestHandler:
    """Tests for the scanner history Lambda handler."""

    def test_returns_401_when_no_auth(self, api_event_no_auth):
        """Handler returns 401 when user_id cannot be extracted."""
        response = handler(api_event_no_auth, None)

        assert response["statusCode"] == 401
        body = json.loads(response["body"])
        assert body["error"] == "UNAUTHORIZED"

    @patch("src.handlers.api_scanner_history.DiscoveryHistoryService")
    def test_returns_200_with_addition_records_including_rationale(
        self,
        mock_service_cls,
        api_event,
        addition_record_with_rationale,
        addition_record_with_null_rationale,
    ):
        """Handler returns 200 with ai_rationale present for addition records."""
        mock_service = MagicMock()
        mock_service_cls.return_value = mock_service
        mock_service.query_history.return_value = PaginatedHistory(
            records=[
                addition_record_with_rationale,
                addition_record_with_null_rationale,
            ],
            next_token=None,
        )

        response = handler(api_event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        records = body["records"]
        assert len(records) == 2

        # First record: non-null rationale
        assert "ai_rationale" in records[0]
        assert isinstance(records[0]["ai_rationale"], str)
        assert len(records[0]["ai_rationale"]) > 0

        # Second record: null rationale
        assert "ai_rationale" in records[1]
        assert records[1]["ai_rationale"] is None

    @patch("src.handlers.api_scanner_history.DiscoveryHistoryService")
    def test_returns_200_with_removal_records_omitting_rationale(
        self,
        mock_service_cls,
        api_event,
        removal_record,
    ):
        """Handler returns 200 with ai_rationale absent for removal records."""
        mock_service = MagicMock()
        mock_service_cls.return_value = mock_service
        mock_service.query_history.return_value = PaginatedHistory(
            records=[removal_record],
            next_token=None,
        )

        response = handler(api_event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        records = body["records"]
        assert len(records) == 1
        assert "ai_rationale" not in records[0]

    @patch("src.handlers.api_scanner_history.DiscoveryHistoryService")
    def test_mixed_records_have_correct_rationale_fields(
        self,
        mock_service_cls,
        api_event,
        addition_record_with_rationale,
        removal_record,
    ):
        """Mixed addition/removal records have correct ai_rationale presence."""
        mock_service = MagicMock()
        mock_service_cls.return_value = mock_service
        mock_service.query_history.return_value = PaginatedHistory(
            records=[addition_record_with_rationale, removal_record],
            next_token=None,
        )

        response = handler(api_event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        records = body["records"]

        # Addition record has ai_rationale
        assert records[0]["action"] == "added"
        assert "ai_rationale" in records[0]

        # Removal record does not have ai_rationale
        assert records[1]["action"] == "removed"
        assert "ai_rationale" not in records[1]

    @patch("src.handlers.api_scanner_history.DiscoveryHistoryService")
    def test_returns_200_with_empty_records(self, mock_service_cls, api_event):
        """Handler returns 200 with empty records list."""
        mock_service = MagicMock()
        mock_service_cls.return_value = mock_service
        mock_service.query_history.return_value = PaginatedHistory(
            records=[], next_token=None
        )

        response = handler(api_event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["records"] == []
        assert body["next_token"] is None

    @patch("src.handlers.api_scanner_history.DiscoveryHistoryService")
    def test_returns_500_on_service_error(self, mock_service_cls, api_event):
        """Handler returns 500 when DiscoveryHistoryService raises."""
        mock_service = MagicMock()
        mock_service_cls.return_value = mock_service
        mock_service.query_history.side_effect = RuntimeError("DDB error")

        response = handler(api_event, None)

        assert response["statusCode"] == 500
        body = json.loads(response["body"])
        assert body["error"] == "INTERNAL_ERROR"

    def test_response_has_cors_headers(self, api_event_no_auth):
        """All responses include CORS headers."""
        response = handler(api_event_no_auth, None)

        assert "headers" in response
        assert response["headers"]["Content-Type"] == "application/json"
        assert "Access-Control-Allow-Origin" in response["headers"]
