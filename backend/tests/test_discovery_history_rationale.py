"""Unit tests for DiscoveryHistoryService ai_rationale handling.

Tests that:
- record_addition includes ai_rationale in DynamoDB put_item (both string and None values)
- record_removal does NOT include ai_rationale in DynamoDB put_item

Requirements: 3.1, 3.2, 3.4
"""

from unittest.mock import MagicMock, patch

import pytest

from src.services.discovery_history_service import DiscoveryHistoryService


@pytest.fixture
def mock_dynamodb():
    """Create a mock DynamoDB resource with mock tables."""
    mock_resource = MagicMock()
    mock_history_table = MagicMock()
    mock_summaries_table = MagicMock()

    def table_selector(name):
        if "DiscoveryHistory" in name:
            return mock_history_table
        return mock_summaries_table

    mock_resource.Table.side_effect = table_selector
    return mock_resource, mock_history_table


@pytest.fixture
def service(mock_dynamodb):
    """Create a DiscoveryHistoryService with mocked DynamoDB."""
    mock_resource, _ = mock_dynamodb
    return DiscoveryHistoryService(dynamodb_resource=mock_resource)


class TestRecordAdditionWithRationale:
    """Tests for record_addition including ai_rationale in DynamoDB put_item."""

    def test_record_addition_includes_ai_rationale_string(self, mock_dynamodb, service):
        """When ai_rationale is a non-None string, it should be in the put_item Item."""
        _, mock_table = mock_dynamodb
        rationale = "AAPL was flagged due to strong volume. Price momentum is positive."

        service.record_addition(
            ticker="AAPL",
            conviction_score=75,
            criteria_met=["market_cap", "volume"],
            user_id="user-123",
            ai_rationale=rationale,
        )

        mock_table.put_item.assert_called_once()
        item = mock_table.put_item.call_args[1]["Item"]
        assert "ai_rationale" in item
        assert item["ai_rationale"] == rationale

    def test_record_addition_omits_ai_rationale_when_none(self, mock_dynamodb, service):
        """When ai_rationale is None, the field should NOT be in the put_item Item."""
        _, mock_table = mock_dynamodb

        service.record_addition(
            ticker="MSFT",
            conviction_score=60,
            criteria_met=["volume", "price_movement"],
            user_id="user-123",
            ai_rationale=None,
        )

        mock_table.put_item.assert_called_once()
        item = mock_table.put_item.call_args[1]["Item"]
        assert "ai_rationale" not in item

    def test_record_addition_default_ai_rationale_is_none(self, mock_dynamodb, service):
        """When ai_rationale is not provided (default None), field should NOT be in put_item."""
        _, mock_table = mock_dynamodb

        service.record_addition(
            ticker="TSLA",
            conviction_score=80,
            criteria_met=["market_cap"],
            user_id="user-456",
        )

        mock_table.put_item.assert_called_once()
        item = mock_table.put_item.call_args[1]["Item"]
        assert "ai_rationale" not in item

    def test_record_addition_persists_other_fields_alongside_rationale(
        self, mock_dynamodb, service
    ):
        """When ai_rationale is present, all other expected fields are also persisted."""
        _, mock_table = mock_dynamodb
        rationale = "Strong fundamentals detected. Volume exceeds threshold."

        service.record_addition(
            ticker="GOOG",
            conviction_score=90,
            criteria_met=["market_cap", "volume", "price_movement"],
            user_id="user-789",
            ai_rationale=rationale,
        )

        mock_table.put_item.assert_called_once()
        item = mock_table.put_item.call_args[1]["Item"]

        # Verify core fields are present
        assert item["ticker"] == "GOOG"
        assert item["conviction_score"] == 90
        assert item["criteria_met"] == ["market_cap", "volume", "price_movement"]
        assert item["user_id"] == "user-789"
        assert item["action"] == "added"
        assert item["reason"] == "scanner-add"
        assert "record_id" in item
        assert "timestamp" in item
        assert "expires_at" in item
        # And ai_rationale
        assert item["ai_rationale"] == rationale


class TestRecordRemovalExcludesRationale:
    """Tests for record_removal NOT including ai_rationale in DynamoDB put_item."""

    def test_record_removal_does_not_include_ai_rationale(self, mock_dynamodb, service):
        """Removal records should never include ai_rationale in the DynamoDB item."""
        _, mock_table = mock_dynamodb

        service.record_removal(
            ticker="AAPL",
            conviction_score=35,
            consecutive_count=5,
            reason="auto-removal",
            user_id="user-123",
        )

        mock_table.put_item.assert_called_once()
        item = mock_table.put_item.call_args[1]["Item"]
        assert "ai_rationale" not in item

    def test_record_removal_has_correct_action(self, mock_dynamodb, service):
        """Removal records should have action='removed' and no ai_rationale."""
        _, mock_table = mock_dynamodb

        service.record_removal(
            ticker="TSLA",
            conviction_score=30,
            consecutive_count=3,
            reason="auto-removal",
            user_id="user-456",
        )

        mock_table.put_item.assert_called_once()
        item = mock_table.put_item.call_args[1]["Item"]
        assert item["action"] == "removed"
        assert "ai_rationale" not in item

    def test_record_removal_persists_removal_specific_fields(self, mock_dynamodb, service):
        """Removal records should include consecutive_count and reason but not ai_rationale."""
        _, mock_table = mock_dynamodb

        service.record_removal(
            ticker="NVDA",
            conviction_score=25,
            consecutive_count=7,
            reason="user-initiated",
            user_id="user-789",
        )

        mock_table.put_item.assert_called_once()
        item = mock_table.put_item.call_args[1]["Item"]

        # Verify removal-specific fields
        assert item["ticker"] == "NVDA"
        assert item["conviction_score"] == 25
        assert item["consecutive_count"] == 7
        assert item["reason"] == "user-initiated"
        assert item["user_id"] == "user-789"
        assert item["action"] == "removed"
        assert "record_id" in item
        assert "timestamp" in item
        assert "expires_at" in item
        # ai_rationale should NOT be present
        assert "ai_rationale" not in item
