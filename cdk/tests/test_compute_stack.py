"""Tests for the ComputeStack (Lambda functions and IAM policies)."""

import aws_cdk as cdk
import aws_cdk.assertions as assertions
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_secretsmanager as secretsmanager

from stacks.compute_stack import ComputeStack


class FakeDataStack(cdk.Stack):
    """Minimal data stack providing DynamoDB table references for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        self.recommendations_table = dynamodb.Table(
            self,
            "Recommendations",
            table_name="Test-Recommendations",
            partition_key=dynamodb.Attribute(
                name="recommendation_id", type=dynamodb.AttributeType.STRING
            ),
        )
        self.portfolio_table = dynamodb.Table(
            self,
            "Portfolio",
            table_name="Test-Portfolio",
            partition_key=dynamodb.Attribute(
                name="user_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="position_id", type=dynamodb.AttributeType.STRING
            ),
        )
        self.paper_trades_table = dynamodb.Table(
            self,
            "PaperTrades",
            table_name="Test-PaperTrades",
            partition_key=dynamodb.Attribute(
                name="trade_id", type=dynamodb.AttributeType.STRING
            ),
        )
        self.agent_activity_table = dynamodb.Table(
            self,
            "AgentActivity",
            table_name="Test-AgentActivity",
            partition_key=dynamodb.Attribute(
                name="run_id", type=dynamodb.AttributeType.STRING
            ),
        )
        self.configuration_table = dynamodb.Table(
            self,
            "Configuration",
            table_name="Test-Configuration",
            partition_key=dynamodb.Attribute(
                name="user_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="config_key", type=dynamodb.AttributeType.STRING
            ),
        )
        self.instrument_cache_table = dynamodb.Table(
            self,
            "InstrumentCache",
            table_name="Test-InstrumentCache",
            partition_key=dynamodb.Attribute(
                name="cache_key", type=dynamodb.AttributeType.STRING
            ),
        )


class FakeSecretsStack(cdk.Stack):
    """Minimal secrets stack providing secret references for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        self.api_keys_secret = secretsmanager.Secret(
            self,
            "TestSecret",
            secret_name="test/api-keys",
        )

    @property
    def api_keys_secret_arn(self) -> str:
        return self.api_keys_secret.secret_arn


def _create_compute_template() -> assertions.Template:
    """Helper to create a ComputeStack template for testing."""
    app = cdk.App()
    data_stack = FakeDataStack(app, "TestData")
    secrets_stack = FakeSecretsStack(app, "TestSecrets")
    compute_stack = ComputeStack(
        app, "TestCompute", data_stack=data_stack, secrets_stack=secrets_stack
    )
    return assertions.Template.from_stack(compute_stack)


class TestLambdaFunctionCount:
    """Verify all Lambda functions are created."""

    def test_creates_nine_lambda_functions(self):
        """ComputeStack should create exactly 9 Lambda functions."""
        template = _create_compute_template()
        template.resource_count_is("AWS::Lambda::Function", 9)

    def test_creates_one_lambda_layer(self):
        """ComputeStack should create 1 Lambda layer for dependencies."""
        template = _create_compute_template()
        template.resource_count_is("AWS::Lambda::LayerVersion", 1)


class TestLambdaFunctionConfigurations:
    """Assert Lambda function timeout, memory, and runtime settings."""

    def test_api_portfolio_timeout_30s(self):
        """api-portfolio Lambda should have 30s timeout."""
        template = _create_compute_template()
        template.has_resource_properties(
            "AWS::Lambda::Function",
            assertions.Match.object_like(
                {
                    "FunctionName": "ai-stock-trading-agent-api-portfolio",
                    "Timeout": 30,
                    "MemorySize": 256,
                }
            ),
        )

    def test_api_recommendations_timeout_30s(self):
        """api-recommendations Lambda should have 30s timeout."""
        template = _create_compute_template()
        template.has_resource_properties(
            "AWS::Lambda::Function",
            assertions.Match.object_like(
                {
                    "FunctionName": "ai-stock-trading-agent-api-recommendations",
                    "Timeout": 30,
                    "MemorySize": 256,
                }
            ),
        )

    def test_api_approve_timeout_60s_512mb(self):
        """api-approve Lambda should have 60s timeout and 512 MB memory."""
        template = _create_compute_template()
        template.has_resource_properties(
            "AWS::Lambda::Function",
            assertions.Match.object_like(
                {
                    "FunctionName": "ai-stock-trading-agent-api-approve",
                    "Timeout": 60,
                    "MemorySize": 512,
                }
            ),
        )

    def test_api_reject_timeout_10s(self):
        """api-reject Lambda should have 10s timeout."""
        template = _create_compute_template()
        template.has_resource_properties(
            "AWS::Lambda::Function",
            assertions.Match.object_like(
                {
                    "FunctionName": "ai-stock-trading-agent-api-reject",
                    "Timeout": 10,
                    "MemorySize": 256,
                }
            ),
        )

    def test_scheduled_analysis_timeout_900s_1024mb(self):
        """scheduled-analysis Lambda should have 15 min timeout and 1024 MB."""
        template = _create_compute_template()
        template.has_resource_properties(
            "AWS::Lambda::Function",
            assertions.Match.object_like(
                {
                    "FunctionName": "ai-stock-trading-agent-scheduled-analysis",
                    "Timeout": 900,
                    "MemorySize": 1024,
                }
            ),
        )

    def test_price_updater_timeout_120s(self):
        """price-updater Lambda should have 120s timeout."""
        template = _create_compute_template()
        template.has_resource_properties(
            "AWS::Lambda::Function",
            assertions.Match.object_like(
                {
                    "FunctionName": "ai-stock-trading-agent-price-updater",
                    "Timeout": 120,
                    "MemorySize": 256,
                }
            ),
        )

    def test_api_market_trends_512mb(self):
        """api-market-trends Lambda should have 512 MB memory."""
        template = _create_compute_template()
        template.has_resource_properties(
            "AWS::Lambda::Function",
            assertions.Match.object_like(
                {
                    "FunctionName": "ai-stock-trading-agent-api-market-trends",
                    "Timeout": 30,
                    "MemorySize": 512,
                }
            ),
        )

    def test_all_lambdas_use_python_312(self):
        """All Lambda functions should use Python 3.12 runtime."""
        template = _create_compute_template()
        resources = template.find_resources(
            "AWS::Lambda::Function",
            {
                "Properties": {
                    "Runtime": "python3.12",
                }
            },
        )
        assert len(resources) == 9

    def test_all_lambdas_have_tracing_active(self):
        """All Lambda functions should have X-Ray tracing active."""
        template = _create_compute_template()
        resources = template.find_resources(
            "AWS::Lambda::Function",
            {
                "Properties": {
                    "TracingConfig": {"Mode": "Active"},
                }
            },
        )
        assert len(resources) == 9


class TestLambdaIAMLeastPrivilege:
    """Assert IAM policies follow least-privilege principles."""

    def test_iam_roles_created_per_function(self):
        """Each Lambda should have its own IAM role (9 roles total)."""
        template = _create_compute_template()
        # Each Lambda function creates its own role
        roles = template.find_resources("AWS::IAM::Role")
        # At least 9 roles (one per function)
        assert len(roles) >= 9

    def test_api_portfolio_has_read_only_dynamo_policy(self):
        """api-portfolio should only have read access to Portfolio table."""
        template = _create_compute_template()
        # Look for IAM policy that grants read-only access to Portfolio table
        template.has_resource_properties(
            "AWS::IAM::Policy",
            assertions.Match.object_like(
                {
                    "PolicyDocument": {
                        "Statement": assertions.Match.array_with(
                            [
                                assertions.Match.object_like(
                                    {
                                        "Action": assertions.Match.array_with(
                                            [
                                                "dynamodb:BatchGetItem",
                                                "dynamodb:GetRecords",
                                                "dynamodb:GetShardIterator",
                                                "dynamodb:Query",
                                                "dynamodb:GetItem",
                                                "dynamodb:Scan",
                                                "dynamodb:ConditionCheckItem",
                                                "dynamodb:DescribeTable",
                                            ]
                                        ),
                                        "Effect": "Allow",
                                    }
                                )
                            ]
                        )
                    }
                }
            ),
        )

    def test_no_dynamodb_star_actions(self):
        """No IAM policy should grant dynamodb:* wildcard actions."""
        template = _create_compute_template()
        policies = template.find_resources("AWS::IAM::Policy")
        for _logical_id, policy in policies.items():
            statements = policy["Properties"]["PolicyDocument"]["Statement"]
            for stmt in statements:
                actions = stmt.get("Action", [])
                if isinstance(actions, str):
                    actions = [actions]
                for action in actions:
                    assert action != "dynamodb:*", (
                        f"Wildcard dynamodb:* found — violates least-privilege"
                    )

    def test_secrets_access_is_read_only(self):
        """Secrets Manager access should be read-only (GetSecretValue, DescribeSecret)."""
        template = _create_compute_template()
        policies = template.find_resources("AWS::IAM::Policy")
        for _logical_id, policy in policies.items():
            statements = policy["Properties"]["PolicyDocument"]["Statement"]
            for stmt in statements:
                actions = stmt.get("Action", [])
                if isinstance(actions, str):
                    actions = [actions]
                for action in actions:
                    if "secretsmanager" in action.lower():
                        assert action in [
                            "secretsmanager:GetSecretValue",
                            "secretsmanager:DescribeSecret",
                        ], f"Unexpected secrets action: {action}"


class TestComputeStackSnapshot:
    """Snapshot test for the entire ComputeStack template."""

    def test_compute_stack_synthesizes_successfully(self):
        """ComputeStack template should synthesize without errors."""
        template = _create_compute_template()
        json_template = template.to_json()
        assert "Resources" in json_template
        assert len(json_template["Resources"]) > 0

    def test_all_lambdas_have_environment_variables(self):
        """All Lambda functions should have environment variables configured."""
        template = _create_compute_template()
        functions = template.find_resources("AWS::Lambda::Function")
        for logical_id, fn in functions.items():
            env_vars = fn["Properties"].get("Environment", {}).get("Variables", {})
            assert "RECOMMENDATIONS_TABLE_NAME" in env_vars, (
                f"{logical_id} missing RECOMMENDATIONS_TABLE_NAME env var"
            )
            assert "API_KEYS_SECRET_ARN" in env_vars, (
                f"{logical_id} missing API_KEYS_SECRET_ARN env var"
            )
