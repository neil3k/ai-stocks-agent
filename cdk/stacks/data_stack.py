"""CDK stack defining DynamoDB tables for the AI Stock Trading Agent."""

from aws_cdk import RemovalPolicy, Stack
from aws_cdk import aws_dynamodb as dynamodb
from constructs import Construct


class DataStack(Stack):
    """DynamoDB tables and Global Secondary Indexes.

    Tables:
    - Recommendations (PK: recommendation_id, GSI: UserRecommendationsIndex)
    - Portfolio (PK: user_id, SK: position_id)
    - PaperTrades (PK: trade_id, GSI: UserTradesIndex)
    - AgentActivity (PK: run_id, GSI: UserActivityIndex)
    - Configuration (PK: user_id, SK: config_key)
    - InstrumentCache (PK: cache_key)

    All tables use:
    - PAY_PER_REQUEST billing mode
    - Encryption at rest (AWS managed)
    - Point-in-time recovery enabled
    - RETAIN removal policy for production safety
    """

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # --- Recommendations Table ---
        self.recommendations_table = dynamodb.Table(
            self,
            "RecommendationsTable",
            table_name="AiStockTradingAgent-Recommendations",
            partition_key=dynamodb.Attribute(
                name="recommendation_id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            encryption=dynamodb.TableEncryption.AWS_MANAGED,
            point_in_time_recovery=True,
            removal_policy=RemovalPolicy.RETAIN,
        )

        self.recommendations_table.add_global_secondary_index(
            index_name="UserRecommendationsIndex",
            partition_key=dynamodb.Attribute(
                name="user_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="created_at", type=dynamodb.AttributeType.STRING
            ),
        )

        # --- Portfolio Table ---
        self.portfolio_table = dynamodb.Table(
            self,
            "PortfolioTable",
            table_name="AiStockTradingAgent-Portfolio",
            partition_key=dynamodb.Attribute(
                name="user_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="position_id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            encryption=dynamodb.TableEncryption.AWS_MANAGED,
            point_in_time_recovery=True,
            removal_policy=RemovalPolicy.RETAIN,
        )

        # --- PaperTrades Table ---
        self.paper_trades_table = dynamodb.Table(
            self,
            "PaperTradesTable",
            table_name="AiStockTradingAgent-PaperTrades",
            partition_key=dynamodb.Attribute(
                name="trade_id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            encryption=dynamodb.TableEncryption.AWS_MANAGED,
            point_in_time_recovery=True,
            removal_policy=RemovalPolicy.RETAIN,
        )

        self.paper_trades_table.add_global_secondary_index(
            index_name="UserTradesIndex",
            partition_key=dynamodb.Attribute(
                name="user_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="entry_date", type=dynamodb.AttributeType.STRING
            ),
        )

        # --- AgentActivity Table ---
        self.agent_activity_table = dynamodb.Table(
            self,
            "AgentActivityTable",
            table_name="AiStockTradingAgent-AgentActivity",
            partition_key=dynamodb.Attribute(
                name="run_id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            encryption=dynamodb.TableEncryption.AWS_MANAGED,
            point_in_time_recovery=True,
            removal_policy=RemovalPolicy.RETAIN,
        )

        self.agent_activity_table.add_global_secondary_index(
            index_name="UserActivityIndex",
            partition_key=dynamodb.Attribute(
                name="user_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="started_at", type=dynamodb.AttributeType.STRING
            ),
        )

        # --- Configuration Table ---
        self.configuration_table = dynamodb.Table(
            self,
            "ConfigurationTable",
            table_name="AiStockTradingAgent-Configuration",
            partition_key=dynamodb.Attribute(
                name="user_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="config_key", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            encryption=dynamodb.TableEncryption.AWS_MANAGED,
            point_in_time_recovery=True,
            removal_policy=RemovalPolicy.RETAIN,
        )

        # --- InstrumentCache Table ---
        self.instrument_cache_table = dynamodb.Table(
            self,
            "InstrumentCacheTable",
            table_name="AiStockTradingAgent-InstrumentCache",
            partition_key=dynamodb.Attribute(
                name="cache_key", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            encryption=dynamodb.TableEncryption.AWS_MANAGED,
            point_in_time_recovery=True,
            removal_policy=RemovalPolicy.RETAIN,
        )
