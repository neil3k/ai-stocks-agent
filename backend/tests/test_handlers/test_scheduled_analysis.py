"""Unit tests for the scheduled-analysis Lambda handler.

Tests the EventBridge-triggered handler that runs the full analysis cycle:
- Loading secrets from Secrets Manager
- Loading watchlist and portfolio state from DynamoDB
- Analysing tickers and generating recommendations
- Storing recommendations with status "pending"
- Logging agent activity records
- Emitting CloudWatch metrics (AnalysisRunDuration, RecommendationsGenerated, AnalysisErrors)

Requirements: 19.1, 19.2, 19.3, 19.4
"""

import json
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch, call

import pytest

from src.handlers.scheduled_analysis import (
    _emit_cloudwatch_metrics,
    _load_min_conviction,
    _load_portfolio_state,
    _load_watchlist,
    _log_agent_activity,
    _store_recommendation,
    handler,
    DEFAULT_MIN_CONVICTION,
    DEFAULT_USER_ID,
    MAX_TICKERS_PER_RUN,
    CLOUDWATCH_NAMESPACE,
)
from src.models.portfolio import Portfolio, Position
from src.models.recommendation import Action, Recommendation


@pytest.fixture
def eventbridge_event():
    """Create a minimal EventBridge scheduled event."""
    return {
        "version": "0",
        "id": "12345678-1234-1234-1234-123456789012",
        "detail-type": "Scheduled Event",
        "source": "aws.events",
        "account": "123456789012",
        "time": "2024-01-15T08:00:00Z",
        "region": "us-east-1",
        "resources": [
            "arn:aws:events:us-east-1:123456789012:rule/scheduled-analysis"
        ],
        "detail": {},
    }


@pytest.fixture
def mock_secrets():
    """Mock API secrets."""
    return {
        "OPENAI_API_KEY": "sk-test-key",
        "ALPHA_VANTAGE_API_KEY": "av-test-key",
        "TRADING212_API_KEY": "t212-test-key",
        "TRADING212_API_SECRET": "t212-test-secret",
    }


@pytest.fixture
def sample_recommendation():
    """Create a sample recommendation for testing."""
    return Recommendation(
        recommendation_id="01HX0001",
        user_id="default",
        ticker="AAPL",
        company_name="Apple Inc",
        action=Action.BUY,
        conviction_score=75,
        suggested_allocation_gbp=3.50,
        quantity=0.0201,
        holding_period_months=18,
        thesis="Strong revenue growth and margin expansion expected.",
        risks=["Valuation above sector median", "China revenue exposure"],
        sub_scores={"quality": 80, "valuation": 70, "trend": 75, "risk": 72, "upside": 78},
        risk_violations=[],
        ai_generated=True,
        created_at=datetime(2024, 1, 15, 8, 5, 0, tzinfo=timezone.utc),
    )


class TestLoadWatchlist:
    """Tests for _load_watchlist."""

    def test_loads_watchlist_from_dynamodb(self):
        """Loads ticker list from Configuration table."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": {
                "user_id": "default",
                "config_key": "watchlist",
                "config_value": '["VWRL.L", "AAPL", "MSFT"]',
            }
        }

        result = _load_watchlist(mock_dynamodb, "default")

        assert result == ["VWRL.L", "AAPL", "MSFT"]
        mock_table.get_item.assert_called_once_with(
            Key={"user_id": "default", "config_key": "watchlist"}
        )

    def test_returns_empty_list_when_no_watchlist(self):
        """Returns empty list when no watchlist config exists."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.get_item.return_value = {}

        result = _load_watchlist(mock_dynamodb, "default")

        assert result == []

    def test_returns_empty_list_on_error(self):
        """Returns empty list when DynamoDB raises an error."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.get_item.side_effect = Exception("Connection timeout")

        result = _load_watchlist(mock_dynamodb, "default")

        assert result == []

    def test_returns_empty_list_for_invalid_json(self):
        """Returns empty list when config_value is not valid JSON list."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": {
                "user_id": "default",
                "config_key": "watchlist",
                "config_value": "not-json",
            }
        }

        result = _load_watchlist(mock_dynamodb, "default")

        assert result == []


class TestLoadMinConviction:
    """Tests for _load_min_conviction."""

    def test_loads_configured_threshold(self):
        """Loads conviction threshold from Configuration table."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": {
                "user_id": "default",
                "config_key": "min_conviction",
                "config_value": "70",
            }
        }

        result = _load_min_conviction(mock_dynamodb, "default")

        assert result == 70

    def test_returns_default_when_not_configured(self):
        """Returns default threshold when no config item exists."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.get_item.return_value = {}

        result = _load_min_conviction(mock_dynamodb, "default")

        assert result == DEFAULT_MIN_CONVICTION

    def test_returns_default_on_invalid_value(self):
        """Returns default threshold when value is not a valid int."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.get_item.return_value = {
            "Item": {
                "user_id": "default",
                "config_key": "min_conviction",
                "config_value": "not-a-number",
            }
        }

        result = _load_min_conviction(mock_dynamodb, "default")

        assert result == DEFAULT_MIN_CONVICTION


class TestLoadPortfolioState:
    """Tests for _load_portfolio_state."""

    def test_loads_portfolio_with_positions_and_cash(self):
        """Loads portfolio with positions and cash from DynamoDB."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.query.return_value = {
            "Items": [
                {
                    "user_id": "default",
                    "position_id": "CASH",
                    "current_value": Decimal("5.25"),
                },
                {
                    "user_id": "default",
                    "position_id": "VWRL.L",
                    "trading212_ticker": "VWRL_EQ",
                    "quantity": Decimal("0.0512"),
                    "average_cost": Decimal("4.85"),
                    "current_price": Decimal("95.20"),
                    "current_value": Decimal("4.87"),
                    "unrealised_pnl": Decimal("0.02"),
                },
            ]
        }

        result = _load_portfolio_state(mock_dynamodb, "default")

        assert result.user_id == "default"
        assert result.available_cash == 5.25
        assert len(result.positions) == 1
        assert result.positions[0].ticker == "VWRL.L"
        assert result.positions[0].quantity == 0.0512
        assert result.total_value == pytest.approx(10.12, abs=0.01)

    def test_returns_empty_portfolio_on_error(self):
        """Returns minimal portfolio when DynamoDB query fails."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.query.side_effect = Exception("Table not found")

        result = _load_portfolio_state(mock_dynamodb, "default")

        assert result.user_id == "default"
        assert result.positions == []
        assert result.available_cash == 0.0
        assert result.total_value == 0.0

    def test_handles_cash_only_portfolio(self):
        """Handles portfolio with cash but no positions."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.query.return_value = {
            "Items": [
                {
                    "user_id": "default",
                    "position_id": "CASH",
                    "current_value": Decimal("10.00"),
                },
            ]
        }

        result = _load_portfolio_state(mock_dynamodb, "default")

        assert result.available_cash == 10.0
        assert result.positions == []
        assert result.total_value == 10.0


class TestStoreRecommendation:
    """Tests for _store_recommendation."""

    def test_stores_recommendation_with_pending_status(self, sample_recommendation):
        """Stores recommendation in DynamoDB with all required fields."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table

        _store_recommendation(mock_dynamodb, sample_recommendation)

        mock_table.put_item.assert_called_once()
        item = mock_table.put_item.call_args[1]["Item"]
        assert item["recommendation_id"] == "01HX0001"
        assert item["ticker"] == "AAPL"
        assert item["status"] == "pending"
        assert item["action"] == "BUY"
        assert item["conviction_score"] == 75
        assert item["ai_generated"] is True
        assert item["order_status"] == "not_submitted"
        # expires_at should be ~3600 seconds after created_at
        expected_expires = int(sample_recommendation.created_at.timestamp()) + 3600
        assert item["expires_at"] == expected_expires

    def test_raises_on_put_item_failure(self, sample_recommendation):
        """Propagates exception when DynamoDB put_item fails."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.put_item.side_effect = Exception("Write capacity exceeded")

        with pytest.raises(Exception, match="Write capacity exceeded"):
            _store_recommendation(mock_dynamodb, sample_recommendation)


class TestLogAgentActivity:
    """Tests for _log_agent_activity."""

    def test_logs_activity_record(self):
        """Logs a complete activity record to AgentActivity table."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table

        started = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        completed = datetime(2024, 1, 15, 8, 4, 30, tzinfo=timezone.utc)

        _log_agent_activity(
            mock_dynamodb,
            user_id="default",
            started_at=started,
            completed_at=completed,
            tickers_analysed=["VWRL.L", "AAPL"],
            recommendations_generated=1,
            errors=[],
            status="completed",
        )

        mock_table.put_item.assert_called_once()
        item = mock_table.put_item.call_args[1]["Item"]
        assert item["user_id"] == "default"
        assert item["started_at"] == "2024-01-15T08:00:00+00:00"
        assert item["completed_at"] == "2024-01-15T08:04:30+00:00"
        assert item["tickers_analysed"] == ["VWRL.L", "AAPL"]
        assert item["recommendations_generated"] == 1
        assert item["errors"] == []
        assert item["trigger_type"] == "scheduled"
        assert item["status"] == "completed"
        assert item["duration_ms"] == 270000  # 4.5 minutes

    def test_logs_activity_with_errors(self):
        """Logs activity record that includes error details."""
        mock_dynamodb = MagicMock()
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table

        started = datetime(2024, 1, 15, 8, 0, 0, tzinfo=timezone.utc)
        completed = datetime(2024, 1, 15, 8, 1, 0, tzinfo=timezone.utc)

        _log_agent_activity(
            mock_dynamodb,
            user_id="default",
            started_at=started,
            completed_at=completed,
            tickers_analysed=["AAPL"],
            recommendations_generated=0,
            errors=[{"ticker": "AAPL", "error": "Timeout"}],
            status="completed",
        )

        item = mock_table.put_item.call_args[1]["Item"]
        assert item["errors"] == [{"ticker": "AAPL", "error": "Timeout"}]
        assert item["duration_ms"] == 60000


class TestEmitCloudWatchMetrics:
    """Tests for _emit_cloudwatch_metrics."""

    @patch("src.handlers.scheduled_analysis._get_cloudwatch_client")
    @patch("src.handlers.scheduled_analysis._utcnow")
    def test_emits_all_three_metrics(self, mock_utcnow, mock_get_client):
        """Emits AnalysisRunDuration, RecommendationsGenerated, AnalysisErrors."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        fixed_time = datetime(2024, 1, 15, 8, 5, 0, tzinfo=timezone.utc)
        mock_utcnow.return_value = fixed_time

        _emit_cloudwatch_metrics(
            tickers_analysed=3,
            recommendations_generated=1,
            errors_count=0,
            duration_ms=270000,
        )

        mock_client.put_metric_data.assert_called_once()
        call_kwargs = mock_client.put_metric_data.call_args[1]
        assert call_kwargs["Namespace"] == CLOUDWATCH_NAMESPACE

        metric_data = call_kwargs["MetricData"]
        metric_names = [m["MetricName"] for m in metric_data]
        assert "AnalysisRunDuration" in metric_names
        assert "RecommendationsGenerated" in metric_names
        assert "AnalysisErrors" in metric_names

        # Verify metric values
        duration_metric = next(m for m in metric_data if m["MetricName"] == "AnalysisRunDuration")
        assert duration_metric["Value"] == 270000
        assert duration_metric["Unit"] == "Milliseconds"

        recs_metric = next(m for m in metric_data if m["MetricName"] == "RecommendationsGenerated")
        assert recs_metric["Value"] == 1
        assert recs_metric["Unit"] == "Count"

        errors_metric = next(m for m in metric_data if m["MetricName"] == "AnalysisErrors")
        assert errors_metric["Value"] == 0
        assert errors_metric["Unit"] == "Count"

    @patch("src.handlers.scheduled_analysis._get_cloudwatch_client")
    def test_handles_cloudwatch_error_gracefully(self, mock_get_client):
        """Does not raise when CloudWatch put_metric_data fails."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        mock_client.put_metric_data.side_effect = Exception("CloudWatch unavailable")

        # Should not raise
        _emit_cloudwatch_metrics(
            tickers_analysed=1,
            recommendations_generated=0,
            errors_count=1,
            duration_ms=5000,
        )


class TestHandler:
    """Tests for the main handler function."""

    @patch("src.handlers.scheduled_analysis._emit_cloudwatch_metrics")
    @patch("src.handlers.scheduled_analysis._log_agent_activity")
    @patch("src.handlers.scheduled_analysis._create_services")
    @patch("src.handlers.scheduled_analysis._load_portfolio_state")
    @patch("src.handlers.scheduled_analysis._load_min_conviction")
    @patch("src.handlers.scheduled_analysis._load_watchlist")
    @patch("src.handlers.scheduled_analysis._get_dynamodb_resource")
    @patch("src.handlers.scheduled_analysis._load_secrets")
    def test_successful_analysis_run(
        self,
        mock_load_secrets,
        mock_get_dynamodb,
        mock_load_watchlist,
        mock_load_min_conviction,
        mock_load_portfolio,
        mock_create_services,
        mock_log_activity,
        mock_emit_metrics,
        eventbridge_event,
        mock_secrets,
    ):
        """Handler runs full analysis cycle successfully."""
        mock_load_secrets.return_value = mock_secrets
        mock_dynamodb = MagicMock()
        mock_get_dynamodb.return_value = mock_dynamodb
        mock_load_watchlist.return_value = ["AAPL", "MSFT"]
        mock_load_min_conviction.return_value = 60

        mock_portfolio = Portfolio(
            user_id="default",
            positions=[],
            available_cash=10.0,
            total_value=10.0,
        )
        mock_load_portfolio.return_value = mock_portfolio

        # Mock services
        mock_market_data = MagicMock()
        mock_analysis_engine = MagicMock()
        mock_risk_engine = MagicMock()
        mock_openai_client = MagicMock()
        mock_rec_generator = MagicMock()

        mock_create_services.return_value = (
            mock_market_data,
            mock_analysis_engine,
            mock_risk_engine,
            mock_openai_client,
            mock_rec_generator,
        )

        # Mock analysis results - one above threshold, one below
        mock_analysis_result_high = MagicMock()
        mock_analysis_result_high.conviction_score = 75
        mock_analysis_result_low = MagicMock()
        mock_analysis_result_low.conviction_score = 45

        mock_analysis_engine.analyse.side_effect = [
            mock_analysis_result_high,
            mock_analysis_result_low,
        ]

        # Mock recommendation
        mock_recommendation = MagicMock()
        mock_recommendation.recommendation_id = "01HX0001"
        mock_recommendation.action = Action.BUY
        mock_recommendation.conviction_score = 75
        mock_recommendation.ticker = "AAPL"
        mock_recommendation.user_id = "default"
        mock_recommendation.company_name = "Apple Inc"
        mock_recommendation.suggested_allocation_gbp = 3.50
        mock_recommendation.quantity = 0.02
        mock_recommendation.holding_period_months = 18
        mock_recommendation.thesis = "Strong growth"
        mock_recommendation.risks = ["Risk 1"]
        mock_recommendation.sub_scores = {}
        mock_recommendation.risk_violations = []
        mock_recommendation.ai_generated = True
        mock_recommendation.created_at = datetime(2024, 1, 15, 8, 5, 0, tzinfo=timezone.utc)

        mock_rec_generator.generate.return_value = mock_recommendation

        result = handler(eventbridge_event, None)

        assert result["status"] == "completed"
        assert result["tickers_analysed"] == 2
        assert result["recommendations_generated"] == 1
        assert result["errors"] == 0

        # Verify analysis was called for both tickers
        assert mock_analysis_engine.analyse.call_count == 2
        # Verify recommendation generated only for high conviction
        assert mock_rec_generator.generate.call_count == 1
        # Verify activity logged
        mock_log_activity.assert_called_once()
        # Verify CloudWatch metrics emitted
        mock_emit_metrics.assert_called_once()

    @patch("src.handlers.scheduled_analysis._emit_cloudwatch_metrics")
    @patch("src.handlers.scheduled_analysis._log_agent_activity")
    @patch("src.handlers.scheduled_analysis._get_dynamodb_resource")
    @patch("src.handlers.scheduled_analysis._load_secrets")
    def test_empty_watchlist_returns_early(
        self,
        mock_load_secrets,
        mock_get_dynamodb,
        mock_log_activity,
        mock_emit_metrics,
        eventbridge_event,
        mock_secrets,
    ):
        """Handler returns early when watchlist is empty."""
        mock_load_secrets.return_value = mock_secrets
        mock_dynamodb = MagicMock()
        mock_get_dynamodb.return_value = mock_dynamodb

        # Mock empty watchlist
        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.get_item.return_value = {}

        result = handler(eventbridge_event, None)

        assert result["status"] == "completed"
        assert result["tickers_analysed"] == 0
        assert result["recommendations_generated"] == 0
        assert result["errors"] == 0

    @patch("src.handlers.scheduled_analysis._emit_cloudwatch_metrics")
    @patch("src.handlers.scheduled_analysis._log_agent_activity")
    @patch("src.handlers.scheduled_analysis._get_dynamodb_resource")
    @patch("src.handlers.scheduled_analysis._load_secrets")
    def test_secrets_failure_marks_run_failed(
        self,
        mock_load_secrets,
        mock_get_dynamodb,
        mock_log_activity,
        mock_emit_metrics,
        eventbridge_event,
    ):
        """Handler marks run as failed when secrets cannot be loaded."""
        mock_load_secrets.side_effect = Exception("Access denied to Secrets Manager")
        mock_dynamodb = MagicMock()
        mock_get_dynamodb.return_value = mock_dynamodb

        result = handler(eventbridge_event, None)

        assert result["status"] == "failed"
        assert result["errors"] == 1
        mock_emit_metrics.assert_called_once()

    @patch("src.handlers.scheduled_analysis._emit_cloudwatch_metrics")
    @patch("src.handlers.scheduled_analysis._log_agent_activity")
    @patch("src.handlers.scheduled_analysis._store_recommendation")
    @patch("src.handlers.scheduled_analysis._create_services")
    @patch("src.handlers.scheduled_analysis._load_portfolio_state")
    @patch("src.handlers.scheduled_analysis._load_min_conviction")
    @patch("src.handlers.scheduled_analysis._load_watchlist")
    @patch("src.handlers.scheduled_analysis._get_dynamodb_resource")
    @patch("src.handlers.scheduled_analysis._load_secrets")
    def test_ticker_error_is_recorded_and_continues(
        self,
        mock_load_secrets,
        mock_get_dynamodb,
        mock_load_watchlist,
        mock_load_min_conviction,
        mock_load_portfolio,
        mock_create_services,
        mock_store_rec,
        mock_log_activity,
        mock_emit_metrics,
        eventbridge_event,
        mock_secrets,
    ):
        """Handler continues to next ticker when one fails."""
        mock_load_secrets.return_value = mock_secrets
        mock_dynamodb = MagicMock()
        mock_get_dynamodb.return_value = mock_dynamodb
        mock_load_watchlist.return_value = ["AAPL", "MSFT"]
        mock_load_min_conviction.return_value = 60

        mock_portfolio = Portfolio(
            user_id="default",
            positions=[],
            available_cash=10.0,
            total_value=10.0,
        )
        mock_load_portfolio.return_value = mock_portfolio

        # Mock services
        mock_market_data = MagicMock()
        mock_analysis_engine = MagicMock()
        mock_risk_engine = MagicMock()
        mock_openai_client = MagicMock()
        mock_rec_generator = MagicMock()

        mock_create_services.return_value = (
            mock_market_data,
            mock_analysis_engine,
            mock_risk_engine,
            mock_openai_client,
            mock_rec_generator,
        )

        # First ticker fails, second succeeds
        mock_market_data.fetch_price_history.side_effect = [
            Exception("Timeout fetching AAPL data"),
            MagicMock(),  # Success for MSFT
        ]
        mock_market_data.fetch_fundamentals.return_value = MagicMock()

        mock_analysis_result = MagicMock()
        mock_analysis_result.conviction_score = 70
        mock_analysis_engine.analyse.return_value = mock_analysis_result

        mock_recommendation = MagicMock()
        mock_recommendation.recommendation_id = "01HX0002"
        mock_recommendation.action = Action.BUY
        mock_recommendation.conviction_score = 70
        mock_recommendation.ticker = "MSFT"
        mock_recommendation.user_id = "default"
        mock_recommendation.company_name = "Microsoft"
        mock_recommendation.suggested_allocation_gbp = 3.0
        mock_recommendation.quantity = 0.01
        mock_recommendation.holding_period_months = 18
        mock_recommendation.thesis = "Growth"
        mock_recommendation.risks = ["Risk"]
        mock_recommendation.sub_scores = {}
        mock_recommendation.risk_violations = []
        mock_recommendation.ai_generated = True
        mock_recommendation.created_at = datetime(2024, 1, 15, 8, 5, 0, tzinfo=timezone.utc)

        mock_rec_generator.generate.return_value = mock_recommendation

        result = handler(eventbridge_event, None)

        # Overall status is still completed (partial success)
        assert result["status"] == "completed"
        assert result["tickers_analysed"] == 2  # Both attempted
        assert result["recommendations_generated"] == 1  # Only MSFT
        assert result["errors"] == 1  # AAPL failed

    @patch("src.handlers.scheduled_analysis._emit_cloudwatch_metrics")
    @patch("src.handlers.scheduled_analysis._log_agent_activity")
    @patch("src.handlers.scheduled_analysis._create_services")
    @patch("src.handlers.scheduled_analysis._load_portfolio_state")
    @patch("src.handlers.scheduled_analysis._load_min_conviction")
    @patch("src.handlers.scheduled_analysis._load_watchlist")
    @patch("src.handlers.scheduled_analysis._get_dynamodb_resource")
    @patch("src.handlers.scheduled_analysis._load_secrets")
    def test_respects_max_tickers_per_run(
        self,
        mock_load_secrets,
        mock_get_dynamodb,
        mock_load_watchlist,
        mock_load_min_conviction,
        mock_load_portfolio,
        mock_create_services,
        mock_log_activity,
        mock_emit_metrics,
        eventbridge_event,
        mock_secrets,
    ):
        """Handler limits tickers per run to MAX_TICKERS_PER_RUN (~8)."""
        mock_load_secrets.return_value = mock_secrets
        mock_dynamodb = MagicMock()
        mock_get_dynamodb.return_value = mock_dynamodb

        # Provide more tickers than the limit
        large_watchlist = [f"TICK{i}" for i in range(20)]
        mock_load_watchlist.return_value = large_watchlist
        mock_load_min_conviction.return_value = 60

        mock_portfolio = Portfolio(
            user_id="default",
            positions=[],
            available_cash=10.0,
            total_value=10.0,
        )
        mock_load_portfolio.return_value = mock_portfolio

        # Mock services - all return below threshold
        mock_market_data = MagicMock()
        mock_analysis_engine = MagicMock()
        mock_risk_engine = MagicMock()
        mock_openai_client = MagicMock()
        mock_rec_generator = MagicMock()

        mock_create_services.return_value = (
            mock_market_data,
            mock_analysis_engine,
            mock_risk_engine,
            mock_openai_client,
            mock_rec_generator,
        )

        mock_analysis_result = MagicMock()
        mock_analysis_result.conviction_score = 45  # Below threshold
        mock_analysis_engine.analyse.return_value = mock_analysis_result

        result = handler(eventbridge_event, None)

        # Only MAX_TICKERS_PER_RUN tickers should be analysed
        assert result["tickers_analysed"] == MAX_TICKERS_PER_RUN
        assert mock_analysis_engine.analyse.call_count == MAX_TICKERS_PER_RUN

    @patch("src.handlers.scheduled_analysis._emit_cloudwatch_metrics")
    @patch("src.handlers.scheduled_analysis._log_agent_activity")
    @patch("src.handlers.scheduled_analysis._create_services")
    @patch("src.handlers.scheduled_analysis._load_portfolio_state")
    @patch("src.handlers.scheduled_analysis._load_min_conviction")
    @patch("src.handlers.scheduled_analysis._load_watchlist")
    @patch("src.handlers.scheduled_analysis._get_dynamodb_resource")
    @patch("src.handlers.scheduled_analysis._load_secrets")
    def test_no_recommendations_below_threshold(
        self,
        mock_load_secrets,
        mock_get_dynamodb,
        mock_load_watchlist,
        mock_load_min_conviction,
        mock_load_portfolio,
        mock_create_services,
        mock_log_activity,
        mock_emit_metrics,
        eventbridge_event,
        mock_secrets,
    ):
        """No recommendations stored when all scores below threshold."""
        mock_load_secrets.return_value = mock_secrets
        mock_dynamodb = MagicMock()
        mock_get_dynamodb.return_value = mock_dynamodb
        mock_load_watchlist.return_value = ["AAPL", "MSFT"]
        mock_load_min_conviction.return_value = 60

        mock_portfolio = Portfolio(
            user_id="default",
            positions=[],
            available_cash=10.0,
            total_value=10.0,
        )
        mock_load_portfolio.return_value = mock_portfolio

        mock_market_data = MagicMock()
        mock_analysis_engine = MagicMock()
        mock_risk_engine = MagicMock()
        mock_openai_client = MagicMock()
        mock_rec_generator = MagicMock()

        mock_create_services.return_value = (
            mock_market_data,
            mock_analysis_engine,
            mock_risk_engine,
            mock_openai_client,
            mock_rec_generator,
        )

        # All scores below threshold
        mock_analysis_result = MagicMock()
        mock_analysis_result.conviction_score = 40
        mock_analysis_engine.analyse.return_value = mock_analysis_result

        result = handler(eventbridge_event, None)

        assert result["recommendations_generated"] == 0
        mock_rec_generator.generate.assert_not_called()

    @patch("src.handlers.scheduled_analysis._emit_cloudwatch_metrics")
    @patch("src.handlers.scheduled_analysis._log_agent_activity")
    @patch("src.handlers.scheduled_analysis._create_services")
    @patch("src.handlers.scheduled_analysis._load_portfolio_state")
    @patch("src.handlers.scheduled_analysis._load_min_conviction")
    @patch("src.handlers.scheduled_analysis._load_watchlist")
    @patch("src.handlers.scheduled_analysis._get_dynamodb_resource")
    @patch("src.handlers.scheduled_analysis._load_secrets")
    def test_emits_duration_metric(
        self,
        mock_load_secrets,
        mock_get_dynamodb,
        mock_load_watchlist,
        mock_load_min_conviction,
        mock_load_portfolio,
        mock_create_services,
        mock_log_activity,
        mock_emit_metrics,
        eventbridge_event,
        mock_secrets,
    ):
        """Handler emits AnalysisRunDuration metric with correct duration."""
        mock_load_secrets.return_value = mock_secrets
        mock_dynamodb = MagicMock()
        mock_get_dynamodb.return_value = mock_dynamodb
        mock_load_watchlist.return_value = ["AAPL"]
        mock_load_min_conviction.return_value = 60

        mock_portfolio = Portfolio(
            user_id="default",
            positions=[],
            available_cash=10.0,
            total_value=10.0,
        )
        mock_load_portfolio.return_value = mock_portfolio

        mock_market_data = MagicMock()
        mock_analysis_engine = MagicMock()
        mock_risk_engine = MagicMock()
        mock_openai_client = MagicMock()
        mock_rec_generator = MagicMock()

        mock_create_services.return_value = (
            mock_market_data,
            mock_analysis_engine,
            mock_risk_engine,
            mock_openai_client,
            mock_rec_generator,
        )

        mock_analysis_result = MagicMock()
        mock_analysis_result.conviction_score = 50
        mock_analysis_engine.analyse.return_value = mock_analysis_result

        handler(eventbridge_event, None)

        # Verify _emit_cloudwatch_metrics was called with duration_ms
        mock_emit_metrics.assert_called_once()
        call_kwargs = mock_emit_metrics.call_args[1]
        assert "duration_ms" in call_kwargs
        assert call_kwargs["duration_ms"] >= 0
        assert call_kwargs["tickers_analysed"] == 1
        assert call_kwargs["recommendations_generated"] == 0
        assert call_kwargs["errors_count"] == 0

    @patch("src.handlers.scheduled_analysis._emit_cloudwatch_metrics")
    @patch("src.handlers.scheduled_analysis._log_agent_activity")
    @patch("src.handlers.scheduled_analysis._create_services")
    @patch("src.handlers.scheduled_analysis._load_portfolio_state")
    @patch("src.handlers.scheduled_analysis._load_min_conviction")
    @patch("src.handlers.scheduled_analysis._load_watchlist")
    @patch("src.handlers.scheduled_analysis._get_dynamodb_resource")
    @patch("src.handlers.scheduled_analysis._load_secrets")
    def test_activity_record_has_correct_fields(
        self,
        mock_load_secrets,
        mock_get_dynamodb,
        mock_load_watchlist,
        mock_load_min_conviction,
        mock_load_portfolio,
        mock_create_services,
        mock_log_activity,
        mock_emit_metrics,
        eventbridge_event,
        mock_secrets,
    ):
        """Activity record contains run_id, started_at, completed_at, duration_ms."""
        mock_load_secrets.return_value = mock_secrets
        mock_dynamodb = MagicMock()
        mock_get_dynamodb.return_value = mock_dynamodb
        mock_load_watchlist.return_value = ["AAPL"]
        mock_load_min_conviction.return_value = 60

        mock_portfolio = Portfolio(
            user_id="default",
            positions=[],
            available_cash=10.0,
            total_value=10.0,
        )
        mock_load_portfolio.return_value = mock_portfolio

        mock_market_data = MagicMock()
        mock_analysis_engine = MagicMock()
        mock_risk_engine = MagicMock()
        mock_openai_client = MagicMock()
        mock_rec_generator = MagicMock()

        mock_create_services.return_value = (
            mock_market_data,
            mock_analysis_engine,
            mock_risk_engine,
            mock_openai_client,
            mock_rec_generator,
        )

        mock_analysis_result = MagicMock()
        mock_analysis_result.conviction_score = 50
        mock_analysis_engine.analyse.return_value = mock_analysis_result

        handler(eventbridge_event, None)

        mock_log_activity.assert_called_once()
        call_args = mock_log_activity.call_args
        # _log_agent_activity is called with positional args:
        # (dynamodb, user_id, started_at, completed_at, tickers_analysed,
        #  recommendations_generated, errors, status=...)
        args = call_args[0]
        kwargs = call_args[1]
        assert args[1] == DEFAULT_USER_ID  # user_id
        assert isinstance(args[2], datetime)  # started_at
        assert isinstance(args[3], datetime)  # completed_at
        assert args[3] >= args[2]  # completed_at >= started_at
        assert args[4] == ["AAPL"]  # tickers_analysed
        assert args[5] == 0  # recommendations_generated
        assert args[6] == []  # errors
        assert kwargs.get("status") == "completed"
