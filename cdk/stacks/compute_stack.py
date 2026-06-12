"""CDK stack defining Lambda functions for the AI Stock Trading Agent."""

from pathlib import Path

from aws_cdk import Duration, Stack
from aws_cdk import aws_lambda as _lambda
from constructs import Construct


class ComputeStack(Stack):
    """Lambda functions with least-privilege IAM roles and shared dependency layer.

    Defines 9 Lambda functions:
    - api-portfolio (30s timeout, 256 MB) - read Portfolio table
    - api-recommendations (30s timeout, 256 MB) - read Recommendations table
    - api-approve (60s timeout, 512 MB) - read/write Recommendations, Portfolio,
      PaperTrades; read secrets
    - api-reject (10s timeout, 256 MB) - write Recommendations table
    - api-performance (30s timeout, 256 MB) - read PaperTrades table
    - api-market-trends (30s timeout, 512 MB) - read secrets (external API calls)
    - api-agent-activity (30s timeout, 256 MB) - read AgentActivity table
    - scheduled-analysis (900s timeout, 1024 MB) - read/write Recommendations,
      Portfolio, AgentActivity, Configuration; read secrets
    - price-updater (120s timeout, 256 MB) - read/write PaperTrades, Portfolio;
      read secrets

    Each function receives a least-privilege IAM role granting only the DynamoDB
    tables and Secrets Manager secret ARNs it requires.

    Requirements: 15.1, 15.6
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        data_stack: Stack,
        secrets_stack: Stack,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # --- Lambda Layer with Python dependencies ---
        self._dependencies_layer = _lambda.LayerVersion(
            self,
            "DependenciesLayer",
            layer_version_name="ai-stock-trading-agent-deps",
            description=(
                "Python dependencies for AI Stock Trading Agent: "
                "pydantic, boto3, requests, yfinance, pandas, numpy, ta, openai"
            ),
            code=_lambda.Code.from_asset(
                str(Path(__file__).resolve().parent.parent / "lambda_layer")
            ),
            compatible_runtimes=[_lambda.Runtime.PYTHON_3_12],
            compatible_architectures=[_lambda.Architecture.X86_64],
        )

        # Path to the backend source code used by all Lambda functions
        backend_code_path = str(
            Path(__file__).resolve().parent.parent.parent / "backend" / "src"
        )

        # Common environment variables shared across all functions
        common_env = {
            "POWERTOOLS_SERVICE_NAME": "ai-stock-trading-agent",
            "RECOMMENDATIONS_TABLE_NAME": data_stack.recommendations_table.table_name,
            "PORTFOLIO_TABLE_NAME": data_stack.portfolio_table.table_name,
            "PAPER_TRADES_TABLE_NAME": data_stack.paper_trades_table.table_name,
            "AGENT_ACTIVITY_TABLE_NAME": data_stack.agent_activity_table.table_name,
            "CONFIGURATION_TABLE_NAME": data_stack.configuration_table.table_name,
            "INSTRUMENT_CACHE_TABLE_NAME": data_stack.instrument_cache_table.table_name,
            "API_KEYS_SECRET_ARN": secrets_stack.api_keys_secret_arn,
        }

        # -----------------------------------------------------------------
        # api-portfolio Lambda (30s, 256 MB)
        # Reads: Portfolio table
        # -----------------------------------------------------------------
        self._api_portfolio_fn = self._create_lambda(
            "ApiPortfolioFn",
            function_name="ai-stock-trading-agent-api-portfolio",
            handler="handlers.api_portfolio.handler",
            code_path=backend_code_path,
            timeout_seconds=30,
            memory_mb=256,
            environment=common_env,
            description="GET /portfolio - Return portfolio state",
        )
        data_stack.portfolio_table.grant_read_data(self._api_portfolio_fn)

        # -----------------------------------------------------------------
        # api-recommendations Lambda (30s, 256 MB)
        # Reads: Recommendations table (including GSI)
        # -----------------------------------------------------------------
        self._api_recommendations_fn = self._create_lambda(
            "ApiRecommendationsFn",
            function_name="ai-stock-trading-agent-api-recommendations",
            handler="handlers.api_recommendations.handler",
            code_path=backend_code_path,
            timeout_seconds=30,
            memory_mb=256,
            environment=common_env,
            description="GET /recommendations - List recommendations",
        )
        data_stack.recommendations_table.grant_read_data(
            self._api_recommendations_fn
        )

        # -----------------------------------------------------------------
        # api-approve Lambda (60s, 512 MB)
        # Read/Write: Recommendations, Portfolio, PaperTrades
        # Read: Secrets (for broker API key)
        # -----------------------------------------------------------------
        self._api_approve_fn = self._create_lambda(
            "ApiApproveFn",
            function_name="ai-stock-trading-agent-api-approve",
            handler="handlers.api_approve.handler",
            code_path=backend_code_path,
            timeout_seconds=60,
            memory_mb=512,
            environment=common_env,
            description="POST /recommendations/{id}/approve - Approve + submit order",
        )
        data_stack.recommendations_table.grant_read_write_data(
            self._api_approve_fn
        )
        data_stack.portfolio_table.grant_read_write_data(self._api_approve_fn)
        data_stack.paper_trades_table.grant_read_write_data(
            self._api_approve_fn
        )
        secrets_stack.api_keys_secret.grant_read(self._api_approve_fn)

        # -----------------------------------------------------------------
        # api-reject Lambda (10s, 256 MB)
        # Read/Write: Recommendations table
        # -----------------------------------------------------------------
        self._api_reject_fn = self._create_lambda(
            "ApiRejectFn",
            function_name="ai-stock-trading-agent-api-reject",
            handler="handlers.api_reject.handler",
            code_path=backend_code_path,
            timeout_seconds=10,
            memory_mb=256,
            environment=common_env,
            description="POST /recommendations/{id}/reject - Reject recommendation",
        )
        data_stack.recommendations_table.grant_read_write_data(
            self._api_reject_fn
        )

        # -----------------------------------------------------------------
        # api-performance Lambda (30s, 256 MB)
        # Reads: PaperTrades table (including GSI)
        # -----------------------------------------------------------------
        self._api_performance_fn = self._create_lambda(
            "ApiPerformanceFn",
            function_name="ai-stock-trading-agent-api-performance",
            handler="handlers.api_performance.handler",
            code_path=backend_code_path,
            timeout_seconds=30,
            memory_mb=256,
            environment=common_env,
            description="GET /performance - Return performance stats",
        )
        data_stack.paper_trades_table.grant_read_data(
            self._api_performance_fn
        )

        # -----------------------------------------------------------------
        # api-market-trends Lambda (30s, 512 MB)
        # Reads: Secrets (for external market data API keys)
        # -----------------------------------------------------------------
        self._api_market_trends_fn = self._create_lambda(
            "ApiMarketTrendsFn",
            function_name="ai-stock-trading-agent-api-market-trends",
            handler="handlers.api_market_trends.handler",
            code_path=backend_code_path,
            timeout_seconds=30,
            memory_mb=512,
            environment=common_env,
            description="GET /market-trends/{ticker} - Return chart data",
        )
        secrets_stack.api_keys_secret.grant_read(self._api_market_trends_fn)

        # -----------------------------------------------------------------
        # api-agent-activity Lambda (30s, 256 MB)
        # Reads: AgentActivity table (including GSI)
        # -----------------------------------------------------------------
        self._api_agent_activity_fn = self._create_lambda(
            "ApiAgentActivityFn",
            function_name="ai-stock-trading-agent-api-agent-activity",
            handler="handlers.api_agent_activity.handler",
            code_path=backend_code_path,
            timeout_seconds=30,
            memory_mb=256,
            environment=common_env,
            description="GET /agent-activity - Return activity log",
        )
        data_stack.agent_activity_table.grant_read_data(
            self._api_agent_activity_fn
        )

        # -----------------------------------------------------------------
        # scheduled-analysis Lambda (900s / 15 min, 1024 MB)
        # Read/Write: Recommendations, Portfolio, AgentActivity, Configuration
        # Read: InstrumentCache, Secrets
        # -----------------------------------------------------------------
        self._scheduled_analysis_fn = self._create_lambda(
            "ScheduledAnalysisFn",
            function_name="ai-stock-trading-agent-scheduled-analysis",
            handler="handlers.scheduled_analysis.handler",
            code_path=backend_code_path,
            timeout_seconds=900,
            memory_mb=1024,
            environment=common_env,
            description="Scheduled analysis - Run full analysis cycle (15 min max)",
        )
        data_stack.recommendations_table.grant_read_write_data(
            self._scheduled_analysis_fn
        )
        data_stack.portfolio_table.grant_read_write_data(
            self._scheduled_analysis_fn
        )
        data_stack.agent_activity_table.grant_read_write_data(
            self._scheduled_analysis_fn
        )
        data_stack.configuration_table.grant_read_data(
            self._scheduled_analysis_fn
        )
        data_stack.instrument_cache_table.grant_read_write_data(
            self._scheduled_analysis_fn
        )
        secrets_stack.api_keys_secret.grant_read(self._scheduled_analysis_fn)

        # -----------------------------------------------------------------
        # price-updater Lambda (120s, 256 MB)
        # Read/Write: PaperTrades, Portfolio
        # Read: Secrets (for market data API keys)
        # -----------------------------------------------------------------
        self._price_updater_fn = self._create_lambda(
            "PriceUpdaterFn",
            function_name="ai-stock-trading-agent-price-updater",
            handler="handlers.price_updater.handler",
            code_path=backend_code_path,
            timeout_seconds=120,
            memory_mb=256,
            environment=common_env,
            description="Price updater - Update paper trade prices daily",
        )
        data_stack.paper_trades_table.grant_read_write_data(
            self._price_updater_fn
        )
        data_stack.portfolio_table.grant_read_write_data(
            self._price_updater_fn
        )
        secrets_stack.api_keys_secret.grant_read(self._price_updater_fn)

    # ------------------------------------------------------------------
    # Helper method to create Lambda functions with standard configuration
    # ------------------------------------------------------------------

    def _create_lambda(
        self,
        construct_id: str,
        *,
        function_name: str,
        handler: str,
        code_path: str,
        timeout_seconds: int,
        memory_mb: int,
        environment: dict[str, str],
        description: str = "",
    ) -> _lambda.Function:
        """Create a Lambda function with shared layer and standard settings."""
        return _lambda.Function(
            self,
            construct_id,
            function_name=function_name,
            runtime=_lambda.Runtime.PYTHON_3_12,
            architecture=_lambda.Architecture.X86_64,
            handler=handler,
            code=_lambda.Code.from_asset(code_path),
            timeout=Duration.seconds(timeout_seconds),
            memory_size=memory_mb,
            layers=[self._dependencies_layer],
            environment=environment,
            description=description,
            tracing=_lambda.Tracing.ACTIVE,
            retry_attempts=2,
        )

    # ------------------------------------------------------------------
    # Public properties exposing Lambda function references
    # ------------------------------------------------------------------

    @property
    def api_portfolio_fn(self) -> _lambda.Function:
        """Lambda function for GET /portfolio."""
        return self._api_portfolio_fn

    @property
    def api_recommendations_fn(self) -> _lambda.Function:
        """Lambda function for GET /recommendations."""
        return self._api_recommendations_fn

    @property
    def api_approve_fn(self) -> _lambda.Function:
        """Lambda function for POST /recommendations/{id}/approve."""
        return self._api_approve_fn

    @property
    def api_reject_fn(self) -> _lambda.Function:
        """Lambda function for POST /recommendations/{id}/reject."""
        return self._api_reject_fn

    @property
    def api_performance_fn(self) -> _lambda.Function:
        """Lambda function for GET /performance."""
        return self._api_performance_fn

    @property
    def api_market_trends_fn(self) -> _lambda.Function:
        """Lambda function for GET /market-trends/{ticker}."""
        return self._api_market_trends_fn

    @property
    def api_agent_activity_fn(self) -> _lambda.Function:
        """Lambda function for GET /agent-activity."""
        return self._api_agent_activity_fn

    @property
    def scheduled_analysis_fn(self) -> _lambda.Function:
        """Lambda function for scheduled analysis (EventBridge trigger)."""
        return self._scheduled_analysis_fn

    @property
    def price_updater_fn(self) -> _lambda.Function:
        """Lambda function for price updater (EventBridge trigger)."""
        return self._price_updater_fn

    @property
    def dependencies_layer(self) -> _lambda.LayerVersion:
        """Shared Lambda layer with Python dependencies."""
        return self._dependencies_layer
