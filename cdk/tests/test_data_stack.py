"""Tests for the DataStack DynamoDB tables and GSIs."""

import aws_cdk as cdk
import aws_cdk.assertions as assertions

from stacks.data_stack import DataStack


def _create_data_template() -> assertions.Template:
    """Helper to create a DataStack template for testing."""
    app = cdk.App()
    stack = DataStack(app, "TestData")
    return assertions.Template.from_stack(stack)


class TestDataStackTableCount:
    """Verify that all expected DynamoDB tables are created."""

    def test_creates_six_tables(self):
        """DataStack should create exactly 6 DynamoDB tables."""
        template = _create_data_template()
        resources = template.find_resources("AWS::DynamoDB::Table")
        assert len(resources) == 6


class TestRecommendationsTable:
    """Assert Recommendations table schema and GSIs."""

    def test_recommendations_table_partition_key(self):
        """Recommendations table PK should be recommendation_id (String)."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-Recommendations",
                    "KeySchema": [
                        {"AttributeName": "recommendation_id", "KeyType": "HASH"},
                    ],
                    "AttributeDefinitions": assertions.Match.array_with(
                        [
                            {
                                "AttributeName": "recommendation_id",
                                "AttributeType": "S",
                            },
                        ]
                    ),
                }
            ),
        )

    def test_recommendations_table_gsi(self):
        """Recommendations table should have UserRecommendationsIndex GSI."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-Recommendations",
                    "GlobalSecondaryIndexes": assertions.Match.array_with(
                        [
                            assertions.Match.object_like(
                                {
                                    "IndexName": "UserRecommendationsIndex",
                                    "KeySchema": [
                                        {
                                            "AttributeName": "user_id",
                                            "KeyType": "HASH",
                                        },
                                        {
                                            "AttributeName": "created_at",
                                            "KeyType": "RANGE",
                                        },
                                    ],
                                }
                            )
                        ]
                    ),
                }
            ),
        )

    def test_recommendations_table_billing_mode(self):
        """Recommendations table should use PAY_PER_REQUEST billing."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-Recommendations",
                    "BillingMode": "PAY_PER_REQUEST",
                }
            ),
        )

    def test_recommendations_table_encryption(self):
        """Recommendations table should have encryption enabled."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-Recommendations",
                    "SSESpecification": {"SSEEnabled": True},
                }
            ),
        )

    def test_recommendations_table_pitr(self):
        """Recommendations table should have point-in-time recovery enabled."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-Recommendations",
                    "PointInTimeRecoverySpecification": {
                        "PointInTimeRecoveryEnabled": True
                    },
                }
            ),
        )


class TestPortfolioTable:
    """Assert Portfolio table schema (composite key)."""

    def test_portfolio_table_composite_key(self):
        """Portfolio table should have user_id PK and position_id SK."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-Portfolio",
                    "KeySchema": [
                        {"AttributeName": "user_id", "KeyType": "HASH"},
                        {"AttributeName": "position_id", "KeyType": "RANGE"},
                    ],
                }
            ),
        )

    def test_portfolio_table_pay_per_request(self):
        """Portfolio table should use PAY_PER_REQUEST billing."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-Portfolio",
                    "BillingMode": "PAY_PER_REQUEST",
                }
            ),
        )

    def test_portfolio_table_pitr(self):
        """Portfolio table should have point-in-time recovery enabled."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-Portfolio",
                    "PointInTimeRecoverySpecification": {
                        "PointInTimeRecoveryEnabled": True
                    },
                }
            ),
        )


class TestPaperTradesTable:
    """Assert PaperTrades table schema and GSI."""

    def test_paper_trades_table_partition_key(self):
        """PaperTrades table PK should be trade_id (String)."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-PaperTrades",
                    "KeySchema": [
                        {"AttributeName": "trade_id", "KeyType": "HASH"},
                    ],
                }
            ),
        )

    def test_paper_trades_table_gsi(self):
        """PaperTrades table should have UserTradesIndex GSI."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-PaperTrades",
                    "GlobalSecondaryIndexes": assertions.Match.array_with(
                        [
                            assertions.Match.object_like(
                                {
                                    "IndexName": "UserTradesIndex",
                                    "KeySchema": [
                                        {
                                            "AttributeName": "user_id",
                                            "KeyType": "HASH",
                                        },
                                        {
                                            "AttributeName": "entry_date",
                                            "KeyType": "RANGE",
                                        },
                                    ],
                                }
                            )
                        ]
                    ),
                }
            ),
        )


class TestAgentActivityTable:
    """Assert AgentActivity table schema and GSI."""

    def test_agent_activity_table_partition_key(self):
        """AgentActivity table PK should be run_id (String)."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-AgentActivity",
                    "KeySchema": [
                        {"AttributeName": "run_id", "KeyType": "HASH"},
                    ],
                }
            ),
        )

    def test_agent_activity_table_gsi(self):
        """AgentActivity table should have UserActivityIndex GSI."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-AgentActivity",
                    "GlobalSecondaryIndexes": assertions.Match.array_with(
                        [
                            assertions.Match.object_like(
                                {
                                    "IndexName": "UserActivityIndex",
                                    "KeySchema": [
                                        {
                                            "AttributeName": "user_id",
                                            "KeyType": "HASH",
                                        },
                                        {
                                            "AttributeName": "started_at",
                                            "KeyType": "RANGE",
                                        },
                                    ],
                                }
                            )
                        ]
                    ),
                }
            ),
        )


class TestConfigurationTable:
    """Assert Configuration table schema."""

    def test_configuration_table_composite_key(self):
        """Configuration table should have user_id PK and config_key SK."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-Configuration",
                    "KeySchema": [
                        {"AttributeName": "user_id", "KeyType": "HASH"},
                        {"AttributeName": "config_key", "KeyType": "RANGE"},
                    ],
                }
            ),
        )


class TestInstrumentCacheTable:
    """Assert InstrumentCache table schema."""

    def test_instrument_cache_table_partition_key(self):
        """InstrumentCache table PK should be cache_key (String)."""
        template = _create_data_template()
        template.has_resource_properties(
            "AWS::DynamoDB::Table",
            assertions.Match.object_like(
                {
                    "TableName": "AiStockTradingAgent-InstrumentCache",
                    "KeySchema": [
                        {"AttributeName": "cache_key", "KeyType": "HASH"},
                    ],
                }
            ),
        )


class TestDataStackSnapshot:
    """Snapshot test for the entire DataStack template."""

    def test_data_stack_synthesizes_successfully(self):
        """DataStack template should synthesize without errors."""
        template = _create_data_template()
        # Verify template is valid JSON with expected resource types
        json_template = template.to_json()
        assert "Resources" in json_template
        assert len(json_template["Resources"]) > 0

    def test_all_tables_have_string_partition_keys(self):
        """All DynamoDB tables should use String type partition keys."""
        template = _create_data_template()
        tables = template.find_resources("AWS::DynamoDB::Table")
        for _logical_id, table in tables.items():
            attr_defs = table["Properties"]["AttributeDefinitions"]
            key_schema = table["Properties"]["KeySchema"]
            # Find the HASH key
            hash_attr_name = next(
                k["AttributeName"] for k in key_schema if k["KeyType"] == "HASH"
            )
            # Verify it's String type
            hash_attr_def = next(
                a for a in attr_defs if a["AttributeName"] == hash_attr_name
            )
            assert hash_attr_def["AttributeType"] == "S"
