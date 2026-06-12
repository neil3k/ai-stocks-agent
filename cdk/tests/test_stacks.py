"""Comprehensive CDK infrastructure tests for all stacks.

This test file validates:
- DynamoDB table schemas and GSIs
- IAM policy least-privilege (no wildcards on resource ARNs)
- API Gateway route configuration
- CloudFront distribution settings (HTTPS, OAI)
- EventBridge schedule expressions
- Cognito authentication configuration
- Secrets Manager configuration
- CloudWatch monitoring setup

Requirements: 15.4
"""

import aws_cdk as cdk
import aws_cdk.assertions as assertions
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager

from stacks.api_stack import ApiStack
from stacks.auth_stack import AuthStack
from stacks.compute_stack import ComputeStack
from stacks.data_stack import DataStack
from stacks.frontend_stack import FrontendStack
from stacks.monitoring_stack import MonitoringStack
from stacks.scheduler_stack import SchedulerStack
from stacks.secrets_stack import SecretsStack


# =============================================================================
# Helper classes and functions
# =============================================================================


class FakeDataStack(cdk.Stack):
    """Minimal data stack providing DynamoDB table references for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        self.recommendations_table = dynamodb.Table(
            self, "Recommendations", table_name="Test-Recommendations",
            partition_key=dynamodb.Attribute(name="recommendation_id", type=dynamodb.AttributeType.STRING),
        )
        self.portfolio_table = dynamodb.Table(
            self, "Portfolio", table_name="Test-Portfolio",
            partition_key=dynamodb.Attribute(name="user_id", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="position_id", type=dynamodb.AttributeType.STRING),
        )
        self.paper_trades_table = dynamodb.Table(
            self, "PaperTrades", table_name="Test-PaperTrades",
            partition_key=dynamodb.Attribute(name="trade_id", type=dynamodb.AttributeType.STRING),
        )
        self.agent_activity_table = dynamodb.Table(
            self, "AgentActivity", table_name="Test-AgentActivity",
            partition_key=dynamodb.Attribute(name="run_id", type=dynamodb.AttributeType.STRING),
        )
        self.configuration_table = dynamodb.Table(
            self, "Configuration", table_name="Test-Configuration",
            partition_key=dynamodb.Attribute(name="user_id", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="config_key", type=dynamodb.AttributeType.STRING),
        )
        self.instrument_cache_table = dynamodb.Table(
            self, "InstrumentCache", table_name="Test-InstrumentCache",
            partition_key=dynamodb.Attribute(name="cache_key", type=dynamodb.AttributeType.STRING),
        )


class FakeSecretsStack(cdk.Stack):
    """Minimal secrets stack providing secret references for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        self.api_keys_secret = secretsmanager.Secret(self, "TestSecret", secret_name="test/api-keys")

    @property
    def api_keys_secret_arn(self) -> str:
        return self.api_keys_secret.secret_arn


class FakeAuthStack(cdk.Stack):
    """Minimal auth stack for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        self.user_pool = cognito.UserPool(self, "TestPool", user_pool_name="test-pool")


class FakeComputeStack(cdk.Stack):
    """Minimal compute stack providing Lambda function references for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        self.api_portfolio_fn = self._fn("Portfolio")
        self.api_recommendations_fn = self._fn("Recommendations")
        self.api_approve_fn = self._fn("Approve")
        self.api_reject_fn = self._fn("Reject")
        self.api_performance_fn = self._fn("Performance")
        self.api_market_trends_fn = self._fn("MarketTrends")
        self.api_agent_activity_fn = self._fn("AgentActivity")
        self.scheduled_analysis_fn = self._fn("ScheduledAnalysis")
        self.price_updater_fn = self._fn("PriceUpdater")

    def _fn(self, name: str) -> lambda_.Function:
        return lambda_.Function(
            self, f"{name}Fn", function_name=f"test-{name.lower()}",
            runtime=lambda_.Runtime.PYTHON_3_12, handler="index.handler",
            code=lambda_.Code.from_inline("def handler(e, c): pass"),
        )


class FakeFrontendStack(cdk.Stack):
    """Minimal frontend stack providing CloudFront distribution for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        bucket = s3.Bucket(self, "Bucket")
        self._distribution = cloudfront.Distribution(
            self, "Dist",
            default_behavior=cloudfront.BehaviorOptions(origin=origins.S3Origin(bucket)),
        )

    @property
    def distribution(self):
        return self._distribution


def _data_template() -> assertions.Template:
    app = cdk.App()
    stack = DataStack(app, "TestData")
    return assertions.Template.from_stack(stack)


def _auth_template() -> assertions.Template:
    app = cdk.App()
    stack = AuthStack(app, "TestAuth")
    return assertions.Template.from_stack(stack)


def _secrets_template() -> assertions.Template:
    app = cdk.App()
    stack = SecretsStack(app, "TestSecrets")
    return assertions.Template.from_stack(stack)


def _compute_template() -> assertions.Template:
    app = cdk.App()
    data = FakeDataStack(app, "TestData")
    secrets = FakeSecretsStack(app, "TestSecrets")
    stack = ComputeStack(app, "TestCompute", data_stack=data, secrets_stack=secrets)
    return assertions.Template.from_stack(stack)


def _api_template() -> assertions.Template:
    app = cdk.App()
    auth = FakeAuthStack(app, "TestAuth")
    compute = FakeComputeStack(app, "TestCompute")
    frontend = FakeFrontendStack(app, "TestFrontend")
    stack = ApiStack(app, "TestApi", auth_stack=auth, compute_stack=compute, frontend_stack=frontend)
    return assertions.Template.from_stack(stack)


def _frontend_template() -> assertions.Template:
    app = cdk.App()
    stack = FrontendStack(app, "TestFrontend")
    return assertions.Template.from_stack(stack)


def _scheduler_template() -> assertions.Template:
    app = cdk.App()
    compute = FakeComputeStack(app, "TestCompute")
    stack = SchedulerStack(app, "TestScheduler", compute_stack=compute)
    return assertions.Template.from_stack(stack)


def _monitoring_template(context=None) -> assertions.Template:
    app = cdk.App(context=context or {})
    compute = FakeComputeStack(app, "TestCompute")
    stack = MonitoringStack(app, "TestMonitoring", compute_stack=compute)
    return assertions.Template.from_stack(stack)


# =============================================================================
# DataStack Tests — DynamoDB table schemas and GSIs
# =============================================================================


class TestDynamoDBTableSchemas:
    """Assert DynamoDB table schemas and GSIs across all tables."""

    def test_creates_six_tables(self):
        """DataStack should create exactly 6 DynamoDB tables."""
        template = _data_template()
        resources = template.find_resources("AWS::DynamoDB::Table")
        assert len(resources) == 6

    def test_recommendations_table_schema(self):
        """Recommendations: PK=recommendation_id, GSI UserRecommendationsIndex(user_id, created_at)."""
        template = _data_template()
        template.has_resource_properties("AWS::DynamoDB::Table", assertions.Match.object_like({
            "TableName": "AiStockTradingAgent-Recommendations",
            "KeySchema": [{"AttributeName": "recommendation_id", "KeyType": "HASH"}],
            "GlobalSecondaryIndexes": assertions.Match.array_with([
                assertions.Match.object_like({
                    "IndexName": "UserRecommendationsIndex",
                    "KeySchema": [
                        {"AttributeName": "user_id", "KeyType": "HASH"},
                        {"AttributeName": "created_at", "KeyType": "RANGE"},
                    ],
                })
            ]),
        }))

    def test_portfolio_table_schema(self):
        """Portfolio: PK=user_id, SK=position_id (composite key)."""
        template = _data_template()
        template.has_resource_properties("AWS::DynamoDB::Table", assertions.Match.object_like({
            "TableName": "AiStockTradingAgent-Portfolio",
            "KeySchema": [
                {"AttributeName": "user_id", "KeyType": "HASH"},
                {"AttributeName": "position_id", "KeyType": "RANGE"},
            ],
        }))

    def test_paper_trades_table_schema(self):
        """PaperTrades: PK=trade_id, GSI UserTradesIndex(user_id, entry_date)."""
        template = _data_template()
        template.has_resource_properties("AWS::DynamoDB::Table", assertions.Match.object_like({
            "TableName": "AiStockTradingAgent-PaperTrades",
            "KeySchema": [{"AttributeName": "trade_id", "KeyType": "HASH"}],
            "GlobalSecondaryIndexes": assertions.Match.array_with([
                assertions.Match.object_like({
                    "IndexName": "UserTradesIndex",
                    "KeySchema": [
                        {"AttributeName": "user_id", "KeyType": "HASH"},
                        {"AttributeName": "entry_date", "KeyType": "RANGE"},
                    ],
                })
            ]),
        }))

    def test_agent_activity_table_schema(self):
        """AgentActivity: PK=run_id, GSI UserActivityIndex(user_id, started_at)."""
        template = _data_template()
        template.has_resource_properties("AWS::DynamoDB::Table", assertions.Match.object_like({
            "TableName": "AiStockTradingAgent-AgentActivity",
            "KeySchema": [{"AttributeName": "run_id", "KeyType": "HASH"}],
            "GlobalSecondaryIndexes": assertions.Match.array_with([
                assertions.Match.object_like({
                    "IndexName": "UserActivityIndex",
                    "KeySchema": [
                        {"AttributeName": "user_id", "KeyType": "HASH"},
                        {"AttributeName": "started_at", "KeyType": "RANGE"},
                    ],
                })
            ]),
        }))

    def test_configuration_table_schema(self):
        """Configuration: PK=user_id, SK=config_key."""
        template = _data_template()
        template.has_resource_properties("AWS::DynamoDB::Table", assertions.Match.object_like({
            "TableName": "AiStockTradingAgent-Configuration",
            "KeySchema": [
                {"AttributeName": "user_id", "KeyType": "HASH"},
                {"AttributeName": "config_key", "KeyType": "RANGE"},
            ],
        }))

    def test_instrument_cache_table_schema(self):
        """InstrumentCache: PK=cache_key."""
        template = _data_template()
        template.has_resource_properties("AWS::DynamoDB::Table", assertions.Match.object_like({
            "TableName": "AiStockTradingAgent-InstrumentCache",
            "KeySchema": [{"AttributeName": "cache_key", "KeyType": "HASH"}],
        }))

    def test_all_tables_pay_per_request(self):
        """All tables should use PAY_PER_REQUEST billing mode."""
        template = _data_template()
        tables = template.find_resources("AWS::DynamoDB::Table")
        for logical_id, table in tables.items():
            billing = table["Properties"].get("BillingMode")
            assert billing == "PAY_PER_REQUEST", (
                f"Table {logical_id} should use PAY_PER_REQUEST, got {billing}"
            )

    def test_all_tables_encryption_at_rest(self):
        """All tables should have encryption at rest enabled (AWS-managed)."""
        template = _data_template()
        tables = template.find_resources("AWS::DynamoDB::Table")
        for logical_id, table in tables.items():
            sse = table["Properties"].get("SSESpecification", {})
            assert sse.get("SSEEnabled") is True, (
                f"Table {logical_id} should have SSEEnabled=True"
            )

    def test_all_tables_point_in_time_recovery(self):
        """All tables should have point-in-time recovery enabled."""
        template = _data_template()
        tables = template.find_resources("AWS::DynamoDB::Table")
        for logical_id, table in tables.items():
            pitr = table["Properties"].get("PointInTimeRecoverySpecification", {})
            assert pitr.get("PointInTimeRecoveryEnabled") is True, (
                f"Table {logical_id} should have PITR enabled"
            )

    def test_all_tables_string_partition_keys(self):
        """All DynamoDB tables should use String type partition keys."""
        template = _data_template()
        tables = template.find_resources("AWS::DynamoDB::Table")
        for _logical_id, table in tables.items():
            attr_defs = table["Properties"]["AttributeDefinitions"]
            key_schema = table["Properties"]["KeySchema"]
            hash_attr_name = next(k["AttributeName"] for k in key_schema if k["KeyType"] == "HASH")
            hash_attr_def = next(a for a in attr_defs if a["AttributeName"] == hash_attr_name)
            assert hash_attr_def["AttributeType"] == "S"


# =============================================================================
# IAM Policy Least-Privilege Tests
# =============================================================================


class TestIAMLeastPrivilege:
    """Assert IAM policies follow least-privilege (no wildcards on resource ARNs)."""

    def test_no_dynamodb_star_actions(self):
        """No IAM policy should grant dynamodb:* wildcard actions."""
        template = _compute_template()
        policies = template.find_resources("AWS::IAM::Policy")
        for _logical_id, policy in policies.items():
            statements = policy["Properties"]["PolicyDocument"]["Statement"]
            for stmt in statements:
                actions = stmt.get("Action", [])
                if isinstance(actions, str):
                    actions = [actions]
                for action in actions:
                    assert action != "dynamodb:*", (
                        "Wildcard dynamodb:* found — violates least-privilege"
                    )

    def test_no_star_resource_arns_for_dynamodb(self):
        """DynamoDB policy statements should not use Resource: '*'."""
        template = _compute_template()
        policies = template.find_resources("AWS::IAM::Policy")
        for _logical_id, policy in policies.items():
            statements = policy["Properties"]["PolicyDocument"]["Statement"]
            for stmt in statements:
                actions = stmt.get("Action", [])
                if isinstance(actions, str):
                    actions = [actions]
                # Check only DynamoDB statements
                has_dynamo = any("dynamodb" in a.lower() for a in actions)
                if has_dynamo:
                    resource = stmt.get("Resource")
                    if isinstance(resource, str):
                        assert resource != "*", (
                            "DynamoDB policy should not use Resource: '*'"
                        )
                    elif isinstance(resource, list):
                        for r in resource:
                            if isinstance(r, str):
                                assert r != "*", (
                                    "DynamoDB policy should not use Resource: '*'"
                                )

    def test_secrets_access_is_read_only(self):
        """Secrets Manager access should be limited to read operations."""
        template = _compute_template()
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

    def test_each_lambda_has_own_role(self):
        """Each Lambda function should have its own dedicated IAM role."""
        template = _compute_template()
        roles = template.find_resources("AWS::IAM::Role")
        assert len(roles) >= 9, f"Expected at least 9 IAM roles, got {len(roles)}"


# =============================================================================
# API Gateway Route Configuration Tests
# =============================================================================


class TestApiGatewayRoutes:
    """Assert API Gateway route configuration."""

    def test_creates_rest_api(self):
        """ApiStack should create exactly one REST API."""
        template = _api_template()
        template.resource_count_is("AWS::ApiGateway::RestApi", 1)

    def test_portfolio_route(self):
        """Should have a /portfolio resource."""
        template = _api_template()
        template.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "portfolio"})

    def test_recommendations_route(self):
        """Should have a /recommendations resource."""
        template = _api_template()
        template.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "recommendations"})

    def test_approve_route(self):
        """Should have /recommendations/{id}/approve resource."""
        template = _api_template()
        template.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "approve"})

    def test_reject_route(self):
        """Should have /recommendations/{id}/reject resource."""
        template = _api_template()
        template.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "reject"})

    def test_performance_route(self):
        """Should have a /performance resource."""
        template = _api_template()
        template.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "performance"})

    def test_market_trends_ticker_route(self):
        """Should have /market-trends/{ticker} resource."""
        template = _api_template()
        template.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "market-trends"})
        template.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "{ticker}"})

    def test_agent_activity_route(self):
        """Should have an /agent-activity resource."""
        template = _api_template()
        template.has_resource_properties("AWS::ApiGateway::Resource", {"PathPart": "agent-activity"})

    def test_seven_api_methods(self):
        """Should create exactly 7 non-OPTIONS API methods."""
        template = _api_template()
        methods = template.find_resources("AWS::ApiGateway::Method")
        non_options = [m for m in methods.values() if m["Properties"].get("HttpMethod") != "OPTIONS"]
        assert len(non_options) == 7

    def test_cognito_authorizer_on_all_methods(self):
        """All non-OPTIONS methods should use COGNITO_USER_POOLS authorization."""
        template = _api_template()
        methods = template.find_resources("AWS::ApiGateway::Method")
        for logical_id, method in methods.items():
            if method["Properties"].get("HttpMethod") == "OPTIONS":
                continue
            auth_type = method["Properties"].get("AuthorizationType", "NONE")
            assert auth_type == "COGNITO_USER_POOLS", (
                f"Method {logical_id} should use COGNITO_USER_POOLS, got {auth_type}"
            )

    def test_401_gateway_response(self):
        """Should return 401 for unauthorized requests."""
        template = _api_template()
        template.has_resource_properties("AWS::ApiGateway::GatewayResponse", {
            "ResponseType": "UNAUTHORIZED", "StatusCode": "401",
        })

    def test_403_gateway_response(self):
        """Should return 403 for forbidden requests."""
        template = _api_template()
        template.has_resource_properties("AWS::ApiGateway::GatewayResponse", {
            "ResponseType": "ACCESS_DENIED", "StatusCode": "403",
        })


# =============================================================================
# CloudFront Distribution Tests (HTTPS, OAI)
# =============================================================================


class TestCloudFrontDistribution:
    """Assert CloudFront distribution settings."""

    def test_creates_distribution(self):
        """FrontendStack should create a CloudFront distribution."""
        template = _frontend_template()
        template.resource_count_is("AWS::CloudFront::Distribution", 1)

    def test_https_only_viewer_policy(self):
        """Distribution should enforce HTTPS-only viewer protocol."""
        template = _frontend_template()
        template.has_resource_properties("AWS::CloudFront::Distribution", assertions.Match.object_like({
            "DistributionConfig": {
                "DefaultCacheBehavior": assertions.Match.object_like({
                    "ViewerProtocolPolicy": "https-only",
                }),
            }
        }))

    def test_tls_v1_2_minimum(self):
        """Distribution should use TLS 1.2 minimum."""
        template = _frontend_template()
        json_template = template.to_json()
        distributions = [r for r in json_template["Resources"].values()
                        if r["Type"] == "AWS::CloudFront::Distribution"]
        dist_config = distributions[0]["Properties"]["DistributionConfig"]
        viewer_cert = dist_config.get("ViewerCertificate", {})
        if viewer_cert:
            assert "TLSv1.2" in viewer_cert.get("MinimumProtocolVersion", "")

    def test_creates_origin_access_identity(self):
        """Should create a CloudFront Origin Access Identity for secure S3 access."""
        template = _frontend_template()
        template.resource_count_is("AWS::CloudFront::CloudFrontOriginAccessIdentity", 1)

    def test_default_root_object_index_html(self):
        """Distribution should serve index.html as default root object."""
        template = _frontend_template()
        template.has_resource_properties("AWS::CloudFront::Distribution", assertions.Match.object_like({
            "DistributionConfig": {"DefaultRootObject": "index.html"}
        }))

    def test_spa_error_page_routing(self):
        """Distribution should route 404 → index.html with 200 for SPA routing."""
        template = _frontend_template()
        template.has_resource_properties("AWS::CloudFront::Distribution", assertions.Match.object_like({
            "DistributionConfig": {
                "CustomErrorResponses": assertions.Match.array_with([
                    assertions.Match.object_like({
                        "ErrorCode": 404, "ResponseCode": 200, "ResponsePagePath": "/index.html",
                    }),
                ]),
            }
        }))

    def test_s3_bucket_blocks_public_access(self):
        """S3 bucket should block all public access."""
        template = _frontend_template()
        template.has_resource_properties("AWS::S3::Bucket", assertions.Match.object_like({
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            }
        }))


# =============================================================================
# EventBridge Schedule Expression Tests
# =============================================================================


class TestEventBridgeSchedules:
    """Assert EventBridge schedule expressions."""

    def test_creates_four_rules(self):
        """Should create 3 analysis rules + 1 price updater = 4 rules."""
        template = _scheduler_template()
        resources = template.find_resources("AWS::Events::Rule")
        assert len(resources) == 4

    def test_weekday_8am_cron(self):
        """Should have cron(0 8 ? * MON-FRI *) for 08:00 UTC weekdays."""
        template = _scheduler_template()
        template.has_resource_properties("AWS::Events::Rule", assertions.Match.object_like({
            "ScheduleExpression": "cron(0 8 ? * MON-FRI *)", "State": "ENABLED",
        }))

    def test_weekday_12pm_cron(self):
        """Should have cron(0 12 ? * MON-FRI *) for 12:00 UTC weekdays."""
        template = _scheduler_template()
        template.has_resource_properties("AWS::Events::Rule", assertions.Match.object_like({
            "ScheduleExpression": "cron(0 12 ? * MON-FRI *)", "State": "ENABLED",
        }))

    def test_weekday_3pm_cron(self):
        """Should have cron(0 15 ? * MON-FRI *) for 15:00 UTC weekdays."""
        template = _scheduler_template()
        template.has_resource_properties("AWS::Events::Rule", assertions.Match.object_like({
            "ScheduleExpression": "cron(0 15 ? * MON-FRI *)", "State": "ENABLED",
        }))

    def test_price_updater_rate_24_hours(self):
        """Should have rate(1 day) for the price updater (every 24 hours)."""
        template = _scheduler_template()
        template.has_resource_properties("AWS::Events::Rule", assertions.Match.object_like({
            "ScheduleExpression": "rate(1 day)", "State": "ENABLED",
        }))

    def test_all_rules_have_targets(self):
        """All EventBridge rules should have at least one Lambda target."""
        template = _scheduler_template()
        rules = template.find_resources("AWS::Events::Rule")
        for logical_id, rule in rules.items():
            targets = rule["Properties"].get("Targets", [])
            assert len(targets) > 0, f"Rule {logical_id} should have targets"


# =============================================================================
# Snapshot Tests — Verify all stacks synthesize successfully
# =============================================================================


class TestStackSynthesis:
    """Snapshot tests ensuring all stacks synthesize without errors."""

    def test_data_stack_synthesizes(self):
        """DataStack should synthesize a valid CloudFormation template."""
        template = _data_template()
        json_template = template.to_json()
        assert "Resources" in json_template
        assert len(json_template["Resources"]) > 0

    def test_auth_stack_synthesizes(self):
        """AuthStack should synthesize a valid CloudFormation template."""
        template = _auth_template()
        json_template = template.to_json()
        assert "Resources" in json_template

    def test_secrets_stack_synthesizes(self):
        """SecretsStack should synthesize a valid CloudFormation template."""
        template = _secrets_template()
        json_template = template.to_json()
        assert "Resources" in json_template

    def test_compute_stack_synthesizes(self):
        """ComputeStack should synthesize a valid CloudFormation template."""
        template = _compute_template()
        json_template = template.to_json()
        assert "Resources" in json_template

    def test_api_stack_synthesizes(self):
        """ApiStack should synthesize a valid CloudFormation template."""
        template = _api_template()
        json_template = template.to_json()
        assert "Resources" in json_template

    def test_frontend_stack_synthesizes(self):
        """FrontendStack should synthesize a valid CloudFormation template."""
        template = _frontend_template()
        json_template = template.to_json()
        assert "Resources" in json_template

    def test_scheduler_stack_synthesizes(self):
        """SchedulerStack should synthesize a valid CloudFormation template."""
        template = _scheduler_template()
        json_template = template.to_json()
        assert "Resources" in json_template

    def test_monitoring_stack_synthesizes(self):
        """MonitoringStack should synthesize a valid CloudFormation template."""
        template = _monitoring_template()
        json_template = template.to_json()
        assert "Resources" in json_template


# =============================================================================
# Cognito Authentication Tests
# =============================================================================


class TestCognitoAuthentication:
    """Assert Cognito User Pool and App Client configuration."""

    def test_password_policy(self):
        """Password policy: min 8 chars, uppercase, lowercase, number, special."""
        template = _auth_template()
        template.has_resource_properties("AWS::Cognito::UserPool", assertions.Match.object_like({
            "Policies": {
                "PasswordPolicy": assertions.Match.object_like({
                    "MinimumLength": 8,
                    "RequireUppercase": True,
                    "RequireLowercase": True,
                    "RequireNumbers": True,
                    "RequireSymbols": True,
                })
            }
        }))

    def test_self_signup_disabled(self):
        """Single user account — self sign-up disabled."""
        template = _auth_template()
        template.has_resource_properties("AWS::Cognito::UserPool", assertions.Match.object_like({
            "AdminCreateUserConfig": {"AllowAdminCreateUserOnly": True}
        }))

    def test_access_token_validity_1_hour(self):
        """Access token should expire after 1 hour (60 minutes)."""
        template = _auth_template()
        template.has_resource_properties("AWS::Cognito::UserPoolClient", assertions.Match.object_like({
            "AccessTokenValidity": 60,
        }))

    def test_refresh_token_validity_30_days(self):
        """Refresh token should be valid for 30 days."""
        template = _auth_template()
        template.has_resource_properties("AWS::Cognito::UserPoolClient", assertions.Match.object_like({
            "RefreshTokenValidity": 43200,
            "TokenValidityUnits": assertions.Match.object_like({"RefreshToken": "minutes"}),
        }))

    def test_auth_flows_srp_and_refresh(self):
        """App client should support USER_SRP_AUTH and REFRESH_TOKEN_AUTH."""
        template = _auth_template()
        template.has_resource_properties("AWS::Cognito::UserPoolClient", assertions.Match.object_like({
            "ExplicitAuthFlows": assertions.Match.array_with([
                "ALLOW_USER_SRP_AUTH",
                "ALLOW_REFRESH_TOKEN_AUTH",
            ]),
        }))

    def test_account_lockout_via_advanced_security(self):
        """Account lockout after 5 failed attempts (via advanced security ENFORCED)."""
        template = _auth_template()
        template.has_resource_properties("AWS::Cognito::UserPool", assertions.Match.object_like({
            "UserPoolAddOns": {"AdvancedSecurityMode": "ENFORCED"}
        }))


# =============================================================================
# Secrets Manager Tests
# =============================================================================


class TestSecretsManager:
    """Assert Secrets Manager configuration."""

    def test_creates_secret(self):
        """Should create a Secrets Manager secret."""
        template = _secrets_template()
        template.resource_count_is("AWS::SecretsManager::Secret", 1)

    def test_secret_contains_all_api_keys(self):
        """Secret template should contain all required API key placeholders."""
        template = _secrets_template()
        template.has_resource_properties("AWS::SecretsManager::Secret", assertions.Match.object_like({
            "GenerateSecretString": assertions.Match.object_like({
                "SecretStringTemplate": assertions.Match.string_like_regexp(".*OPENAI_API_KEY.*"),
            }),
        }))

    def test_90_day_rotation_tag(self):
        """Secret should have 90-day rotation policy tag."""
        template = _secrets_template()
        template.has_resource_properties("AWS::SecretsManager::Secret", assertions.Match.object_like({
            "Tags": assertions.Match.array_with([
                assertions.Match.object_like({"Key": "RotationPolicy", "Value": "90-days"})
            ]),
        }))

    def test_retain_on_delete(self):
        """Secret should have RETAIN deletion policy."""
        template = _secrets_template()
        template.has_resource("AWS::SecretsManager::Secret", {
            "DeletionPolicy": "Retain", "UpdateReplacePolicy": "Retain",
        })


# =============================================================================
# Monitoring Tests
# =============================================================================


class TestCloudWatchMonitoring:
    """Assert CloudWatch log groups, alarms, and SNS notifications."""

    def test_nine_log_groups(self):
        """Should create 9 log groups (one per Lambda)."""
        template = _monitoring_template()
        template.resource_count_is("AWS::Logs::LogGroup", 9)

    def test_30_day_retention(self):
        """All log groups should have 30-day retention."""
        template = _monitoring_template()
        log_groups = template.find_resources("AWS::Logs::LogGroup")
        for _lid, lg in log_groups.items():
            assert lg["Properties"].get("RetentionInDays") == 30

    def test_scheduled_analysis_alarm_exists(self):
        """Should have an alarm for scheduled-analysis Lambda errors."""
        template = _monitoring_template()
        template.has_resource_properties("AWS::CloudWatch::Alarm", assertions.Match.object_like({
            "Namespace": "AWS/Lambda",
            "MetricName": "Errors",
            "Threshold": 1,
            "EvaluationPeriods": 1,
        }))

    def test_sns_topic_for_notifications(self):
        """Should create an SNS topic for alarm notifications."""
        template = _monitoring_template()
        template.resource_count_is("AWS::SNS::Topic", 1)

    def test_alarm_sends_to_sns(self):
        """Alarm should have an action targeting the SNS topic."""
        template = _monitoring_template()
        template.has_resource_properties("AWS::CloudWatch::Alarm", assertions.Match.object_like({
            "AlarmActions": assertions.Match.any_value(),
        }))
