"""Unit tests for the api-agent-activity Lambda handler."""

import json
from unittest.mock import MagicMock, patch

import pytest

from src.handlers.api_agent_activity import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    format_activity_record,
    handler,
    query_agent_activity,
)


@pytest.fixture
def mock_table():
    """Create a mock DynamoDB table."""
    table = MagicMock()
    return table


@pytest.fixture
def sample_activity_items():
    """Sample DynamoDB items representing agent activity records."""
    return [
        {
            "run_id": "01HX0001",
            "user_id": "user-123",
            "started_at": "2024-01-15T08:00:00Z",
            "completed_at": "2024-01-15T08:04:30Z",
            "tickers_analysed": ["VWRL.L", "AAPL", "MSFT"],
            "recommendations_generated": 1,
            "errors": [],
            "trigger_type": "scheduled",
            "status": "completed",
            "duration_ms": 270000,
        },
        {
            "run_id": "01HX0002",
            "user_id": "user-123",
            "started_at": "2024-01-15T12:00:00Z",
            "completed_at": "2024-01-15T12:03:00Z",
            "tickers_analysed": ["VWRL.L"],
            "recommendations_generated": 0,
            "errors": [{"ticker": "AAPL", "error": "Timeout fetching data"}],
            "trigger_type": "scheduled",
            "status": "completed",
            "duration_ms": 180000,
        },
    ]


def _make_event(user_id="user-123", query_params=None):
    """Helper to create a mock API Gateway event."""
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": user_id,
                }
            }
        },
        "queryStringParameters": query_params,
    }
    return event


class TestFormatActivityRecord:
    """Tests for format_activity_record."""

    def test_formats_complete_record(self, sample_activity_items):
        """Test formatting a complete activity record."""
        result = format_activity_record(sample_activity_items[0])

        assert result["run_id"] == "01HX0001"
        assert result["started_at"] == "2024-01-15T08:00:00Z"
        assert result["completed_at"] == "2024-01-15T08:04:30Z"
        assert result["tickers_analysed"] == ["VWRL.L", "AAPL", "MSFT"]
        assert result["recommendations_generated"] == 1
        assert result["errors"] == []
        assert result["trigger_type"] == "scheduled"
        assert result["status"] == "completed"
        assert result["duration_ms"] == 270000

    def test_formats_record_with_errors(self, sample_activity_items):
        """Test formatting a record that contains errors."""
        result = format_activity_record(sample_activity_items[1])

        assert result["run_id"] == "01HX0002"
        assert len(result["errors"]) == 1
        assert result["errors"][0]["ticker"] == "AAPL"

    def test_handles_missing_fields(self):
        """Test formatting a record with missing optional fields."""
        item = {"run_id": "01HX0003"}
        result = format_activity_record(item)

        assert result["run_id"] == "01HX0003"
        assert result["started_at"] == ""
        assert result["completed_at"] == ""
        assert result["tickers_analysed"] == []
        assert result["recommendations_generated"] == 0
        assert result["errors"] == []
        assert result["trigger_type"] == ""
        assert result["status"] == ""
        assert result["duration_ms"] == 0


class TestQueryAgentActivity:
    """Tests for query_agent_activity."""

    def test_queries_with_user_id(self, mock_table):
        """Test basic query by user_id."""
        mock_table.query.return_value = {"Items": [], "Count": 0}

        query_agent_activity(mock_table, "user-123", 20)

        mock_table.query.assert_called_once()
        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["IndexName"] == "UserActivityIndex"
        assert call_kwargs["ScanIndexForward"] is False
        assert call_kwargs["Limit"] == 20

    def test_queries_with_next_token(self, mock_table):
        """Test query with pagination token."""
        mock_table.query.return_value = {"Items": [], "Count": 0}
        next_token = json.dumps(
            {
                "run_id": "01HX0001",
                "user_id": "user-123",
                "started_at": "2024-01-15T08:00:00Z",
            }
        )

        query_agent_activity(mock_table, "user-123", 20, next_token)

        call_kwargs = mock_table.query.call_args[1]
        assert "ExclusiveStartKey" in call_kwargs
        assert call_kwargs["ExclusiveStartKey"]["run_id"] == "01HX0001"

    def test_ignores_invalid_next_token(self, mock_table):
        """Test query gracefully handles invalid next_token."""
        mock_table.query.return_value = {"Items": [], "Count": 0}

        query_agent_activity(mock_table, "user-123", 20, "invalid-json")

        call_kwargs = mock_table.query.call_args[1]
        assert "ExclusiveStartKey" not in call_kwargs

    def test_retries_on_transient_error(self, mock_table):
        """Test retry logic on transient DynamoDB errors."""
        from botocore.exceptions import ClientError

        transient_error = ClientError(
            {"Error": {"Code": "ThrottlingException", "Message": "Rate exceeded"},
             "ResponseMetadata": {"HTTPStatusCode": 429}},
            "Query",
        )
        mock_table.query.side_effect = [
            transient_error,
            {"Items": [], "Count": 0},
        ]

        result = query_agent_activity(mock_table, "user-123", 20)

        assert result == {"Items": [], "Count": 0}
        assert mock_table.query.call_count == 2

    def test_raises_non_retryable_error(self, mock_table):
        """Test non-retryable errors are raised immediately."""
        from botocore.exceptions import ClientError

        non_retryable_error = ClientError(
            {"Error": {"Code": "ValidationException", "Message": "Bad request"},
             "ResponseMetadata": {"HTTPStatusCode": 400}},
            "Query",
        )
        mock_table.query.side_effect = non_retryable_error

        with pytest.raises(ClientError):
            query_agent_activity(mock_table, "user-123", 20)

        assert mock_table.query.call_count == 1


class TestHandler:
    """Tests for the Lambda handler function."""

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_returns_activities_successfully(
        self, mock_get_table, mock_table, sample_activity_items
    ):
        """Test successful activity listing."""
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {
            "Items": sample_activity_items,
            "Count": 2,
        }
        event = _make_event()

        result = handler(event, None)

        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert len(body["activities"]) == 2
        assert body["activities"][0]["run_id"] == "01HX0001"
        assert body["next_token"] is None

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_returns_next_token_when_more_results(
        self, mock_get_table, mock_table, sample_activity_items
    ):
        """Test pagination token returned when more results available."""
        mock_get_table.return_value = mock_table
        last_key = {
            "run_id": "01HX0002",
            "user_id": "user-123",
            "started_at": "2024-01-15T12:00:00Z",
        }
        mock_table.query.return_value = {
            "Items": sample_activity_items[:1],
            "Count": 1,
            "LastEvaluatedKey": last_key,
        }
        event = _make_event(query_params={"limit": "1"})

        result = handler(event, None)

        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert len(body["activities"]) == 1
        assert body["next_token"] is not None
        # Verify token can be decoded
        decoded_token = json.loads(body["next_token"])
        assert decoded_token["run_id"] == "01HX0002"

    def test_returns_401_for_unauthenticated_request(self):
        """Test unauthorized response when no user_id in claims."""
        event = {
            "requestContext": {},
            "queryStringParameters": None,
        }

        result = handler(event, None)

        assert result["statusCode"] == 401
        body = json.loads(result["body"])
        assert body["error"] == "UNAUTHORIZED"

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_uses_default_limit(self, mock_get_table, mock_table):
        """Test default limit is applied when not specified."""
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": [], "Count": 0}
        event = _make_event()

        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["Limit"] == DEFAULT_LIMIT

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_clamps_limit_to_max(self, mock_get_table, mock_table):
        """Test limit is clamped to MAX_LIMIT."""
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": [], "Count": 0}
        event = _make_event(query_params={"limit": "500"})

        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["Limit"] == MAX_LIMIT

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_clamps_limit_minimum_to_1(self, mock_get_table, mock_table):
        """Test limit is at minimum 1."""
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": [], "Count": 0}
        event = _make_event(query_params={"limit": "0"})

        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["Limit"] == 1

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_handles_non_numeric_limit(self, mock_get_table, mock_table):
        """Test non-numeric limit falls back to default."""
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": [], "Count": 0}
        event = _make_event(query_params={"limit": "abc"})

        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert call_kwargs["Limit"] == DEFAULT_LIMIT

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_returns_500_on_unexpected_error(self, mock_get_table, mock_table):
        """Test 500 response on unexpected errors."""
        mock_get_table.return_value = mock_table
        mock_table.query.side_effect = Exception("Connection refused")
        event = _make_event()

        result = handler(event, None)

        assert result["statusCode"] == 500
        body = json.loads(result["body"])
        assert body["error"] == "INTERNAL_ERROR"

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_returns_empty_activities_list(self, mock_get_table, mock_table):
        """Test empty result when no activity records exist."""
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": [], "Count": 0}
        event = _make_event()

        result = handler(event, None)

        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["activities"] == []
        assert body["next_token"] is None

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_passes_next_token_to_query(self, mock_get_table, mock_table):
        """Test next_token from query params is passed to DynamoDB query."""
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": [], "Count": 0}
        token = json.dumps(
            {
                "run_id": "01HX0001",
                "user_id": "user-123",
                "started_at": "2024-01-15T08:00:00Z",
            }
        )
        event = _make_event(query_params={"next_token": token})

        handler(event, None)

        call_kwargs = mock_table.query.call_args[1]
        assert "ExclusiveStartKey" in call_kwargs

    @patch("src.handlers.api_agent_activity.get_dynamodb_table")
    def test_response_includes_cors_headers(self, mock_get_table, mock_table):
        """Test CORS headers are present in the response."""
        mock_get_table.return_value = mock_table
        mock_table.query.return_value = {"Items": [], "Count": 0}
        event = _make_event()

        result = handler(event, None)

        assert "headers" in result
        assert result["headers"]["Content-Type"] == "application/json"
        assert "Access-Control-Allow-Origin" in result["headers"]
