"""Discovery history service for persisting scanner watchlist events.

Manages DynamoDB records for ticker additions, removals, and scan summaries
in the DiscoveryHistory table.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Optional

import boto3
from boto3.dynamodb.conditions import Key

from src.models.scanner import (
    DiscoveryRecord,
    HistoryAction,
    PaginatedHistory,
    ScanSummary,
)

logger = logging.getLogger(__name__)

# Table names
DISCOVERY_HISTORY_TABLE_NAME = "AiStockTradingAgent-DiscoveryHistory"
SCAN_SUMMARIES_TABLE_NAME = "AiStockTradingAgent-ScanSummaries"

# TTL: 90 days in seconds
TTL_DAYS = 90
TTL_SECONDS = TTL_DAYS * 24 * 60 * 60


def _generate_record_id() -> str:
    """Generate a ULID-like record ID that is sortable by time.

    Uses a timestamp prefix followed by random characters for uniqueness.
    """
    import uuid

    # Use timestamp prefix for sortability + uuid suffix for uniqueness
    timestamp_ms = int(time.time() * 1000)
    unique_suffix = uuid.uuid4().hex[:12]
    return f"{timestamp_ms:013d}-{unique_suffix}"


class DiscoveryHistoryService:
    """Manages discovery history records in DynamoDB.

    Provides methods for recording watchlist additions, removals,
    scan summaries, and querying history with pagination.

    Args:
        dynamodb_resource: Optional boto3 DynamoDB resource. If None,
            creates a new resource using default credentials.
    """

    def __init__(self, dynamodb_resource=None):
        self._dynamodb = dynamodb_resource or boto3.resource("dynamodb")
        self._history_table = self._dynamodb.Table(DISCOVERY_HISTORY_TABLE_NAME)
        self._summaries_table = self._dynamodb.Table(SCAN_SUMMARIES_TABLE_NAME)

    def record_addition(
        self,
        ticker: str,
        conviction_score: int,
        criteria_met: list[str],
        user_id: str,
        ai_rationale: Optional[str] = None,
    ) -> None:
        """Record a watchlist addition event.

        Persists a DiscoveryHistory record with action='added', including
        the screening criteria satisfied and optional AI rationale.

        Args:
            ticker: Ticker symbol added to watchlist.
            conviction_score: Conviction score at time of addition.
            criteria_met: List of screening criteria the ticker satisfied.
            user_id: Owner user ID.
            ai_rationale: AI-generated screening rationale (None on failure
                or when rationale generation is skipped).
        """
        now = datetime.now(timezone.utc)
        record_id = _generate_record_id()
        expires_at = int(now.timestamp()) + TTL_SECONDS

        item = {
            "user_id": user_id,
            "record_id": record_id,
            "ticker": ticker,
            "action": HistoryAction.ADDED.value,
            "timestamp": now.isoformat(),
            "conviction_score": conviction_score,
            "criteria_met": criteria_met,
            "reason": "scanner-add",
            "expires_at": expires_at,
        }

        if ai_rationale is not None:
            item["ai_rationale"] = ai_rationale

        try:
            self._history_table.put_item(Item=item)
            logger.info(
                "Recorded addition for %s (score: %d, rationale: %s)",
                ticker,
                conviction_score,
                "present" if ai_rationale else "absent",
            )
        except Exception as e:
            logger.error(
                "Failed to record addition for %s: %s",
                ticker,
                str(e),
            )
            raise

    def record_removal(
        self,
        ticker: str,
        conviction_score: int,
        consecutive_count: int,
        reason: str,
        user_id: str,
    ) -> None:
        """Record a watchlist removal event.

        Persists a DiscoveryHistory record with action='removed'.
        Removal records do NOT include ai_rationale.

        Args:
            ticker: Ticker symbol removed from watchlist.
            conviction_score: Conviction score at time of removal.
            consecutive_count: Number of consecutive low-score runs.
            reason: Reason for removal (e.g. 'auto-removal', 'user-initiated').
            user_id: Owner user ID.
        """
        now = datetime.now(timezone.utc)
        record_id = _generate_record_id()
        expires_at = int(now.timestamp()) + TTL_SECONDS

        item = {
            "user_id": user_id,
            "record_id": record_id,
            "ticker": ticker,
            "action": HistoryAction.REMOVED.value,
            "timestamp": now.isoformat(),
            "conviction_score": conviction_score,
            "consecutive_count": consecutive_count,
            "reason": reason,
            "expires_at": expires_at,
        }

        try:
            self._history_table.put_item(Item=item)
            logger.info(
                "Recorded removal for %s (score: %d, reason: %s)",
                ticker,
                conviction_score,
                reason,
            )
        except Exception as e:
            logger.error(
                "Failed to record removal for %s: %s",
                ticker,
                str(e),
            )
            raise

    def record_scan_summary(self, summary: ScanSummary, user_id: str) -> None:
        """Persist a scan cycle summary.

        Args:
            summary: ScanSummary object with scan cycle results.
            user_id: Owner user ID.
        """
        expires_at = int(summary.timestamp.timestamp()) + TTL_SECONDS

        item = {
            "user_id": user_id,
            "scan_id": summary.scan_id,
            "timestamp": summary.timestamp.isoformat(),
            "universe_size": summary.universe_size,
            "screened_count": summary.screened_count,
            "passing_count": summary.passing_count,
            "tickers_added": summary.tickers_added,
            "tickers_removed": summary.tickers_removed,
            "cursor_position": summary.cursor_position,
            "completed_full_universe": summary.completed_full_universe,
            "errors": summary.errors,
            "expires_at": expires_at,
        }

        try:
            self._summaries_table.put_item(Item=item)
            logger.info(
                "Recorded scan summary %s (added: %d, removed: %d)",
                summary.scan_id,
                summary.tickers_added,
                summary.tickers_removed,
            )
        except Exception as e:
            logger.error(
                "Failed to record scan summary %s: %s",
                summary.scan_id,
                str(e),
            )
            raise

    def query_history(
        self,
        user_id: str,
        limit: int = 20,
        next_token: Optional[str] = None,
    ) -> PaginatedHistory:
        """Query discovery history in reverse chronological order.

        Args:
            user_id: Owner user ID.
            limit: Maximum number of records to return (default 20).
            next_token: Pagination token from a previous query.

        Returns:
            PaginatedHistory with records and optional next_token.
        """
        import base64
        import json as json_module

        query_kwargs = {
            "KeyConditionExpression": Key("user_id").eq(user_id),
            "ScanIndexForward": False,  # Reverse chronological order
            "Limit": limit,
        }

        if next_token:
            try:
                exclusive_start_key = json_module.loads(
                    base64.b64decode(next_token).decode("utf-8")
                )
                query_kwargs["ExclusiveStartKey"] = exclusive_start_key
            except (ValueError, KeyError):
                logger.warning("Invalid pagination token, ignoring")

        try:
            response = self._history_table.query(**query_kwargs)
        except Exception as e:
            logger.error("Failed to query history for %s: %s", user_id, str(e))
            raise

        records = []
        for item in response.get("Items", []):
            record = DiscoveryRecord(
                record_id=item["record_id"],
                user_id=item["user_id"],
                ticker=item["ticker"],
                action=HistoryAction(item["action"]),
                timestamp=datetime.fromisoformat(item["timestamp"]),
                conviction_score=item.get("conviction_score"),
                criteria_met=item.get("criteria_met", []),
                consecutive_count=item.get("consecutive_count"),
                reason=item.get("reason"),
                ai_rationale=item.get("ai_rationale"),
                expires_at=item["expires_at"],
            )
            records.append(record)

        # Build next_token if there are more results
        result_next_token = None
        last_evaluated_key = response.get("LastEvaluatedKey")
        if last_evaluated_key:
            result_next_token = base64.b64encode(
                json_module.dumps(last_evaluated_key).encode("utf-8")
            ).decode("utf-8")

        return PaginatedHistory(records=records, next_token=result_next_token)
