"""Tests for the ApiStack (API Gateway REST API with Cognito authorizer)."""

import aws_cdk as cdk
import aws_cdk.assertions as assertions
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from constructs import Construct

from stacks.api_stack import ApiStack


class FakeAuthStack(cdk.Stack):
    """Minimal auth stack for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        self.user_pool = cognito.UserPool(
            self, "TestPool", user_pool_name="test-pool"
        )


class FakeComputeStack(cdk.Stack):
    """Minimal compute stack providing Lambda function references for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        self.api_portfolio_fn = self._create_fn("Portfolio")
        self.api_recommendations_fn = self._create_fn("Recommendations")
        self.api_approve_fn = self._create_fn("Approve")
        self.api_reject_fn = self._create_fn("Reject")
        self.api_performance_fn = self._create_fn("Performance")
        self.api_market_trends_fn = self._create_fn("MarketTrends")
        self.api_agent_activity_fn = self._create_fn("AgentActivity")

    def _create_fn(self, name: str) -> lambda_.Function:
        return lambda_.Function(
            self,
            f"{name}Fn",
            function_name=f"test-{name.lower()}",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_inline("def handler(e, c): pass"),
        )


class FakeFrontendStack(cdk.Stack):
    """Minimal frontend stack providing CloudFront distribution for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        bucket = s3.Bucket(self, "Bucket")
        self._distribution = cloudfront.Distribution(
            self,
            "Dist",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3Origin(bucket),
            ),
        )

    @property
    def distribution(self):
        return self._distribution


def _create_api_template() -> assertions.Template:
    """Helper to create an ApiStack template for testing."""
    app = cdk.App()
    auth = FakeAuthStack(app, "TestAuth")
    compute = FakeComputeStack(app, "TestCompute")
    frontend = FakeFrontendStack(app, "TestFrontend")
    api_stack = ApiStack(
        app,
        "TestApi",
        auth_stack=auth,
        compute_stack=compute,
        frontend_stack=frontend,
    )
    return assertions.Template.from_stack(api_stack)


class TestApiGatewayCreation:
    """Assert REST API creation and naming."""

    def test_creates_rest_api(self):
        """ApiStack should create a REST API."""
        template = _create_api_template()
        template.resource_count_is("AWS::ApiGateway::RestApi", 1)

    def test_rest_api_name(self):
        """REST API should be named correctly."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::RestApi",
            assertions.Match.object_like(
                {
                    "Name": "ai-stock-trading-agent-api",
                }
            ),
        )


class TestApiGatewayRoutes:
    """Assert all expected API routes are configured."""

    def test_portfolio_resource_exists(self):
        """Should have a /portfolio resource."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Resource",
            assertions.Match.object_like(
                {
                    "PathPart": "portfolio",
                }
            ),
        )

    def test_recommendations_resource_exists(self):
        """Should have a /recommendations resource."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Resource",
            assertions.Match.object_like(
                {
                    "PathPart": "recommendations",
                }
            ),
        )

    def test_recommendations_id_resource_exists(self):
        """Should have a /recommendations/{id} resource."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Resource",
            assertions.Match.object_like(
                {
                    "PathPart": "{id}",
                }
            ),
        )

    def test_approve_resource_exists(self):
        """Should have a /recommendations/{id}/approve resource."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Resource",
            assertions.Match.object_like(
                {
                    "PathPart": "approve",
                }
            ),
        )

    def test_reject_resource_exists(self):
        """Should have a /recommendations/{id}/reject resource."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Resource",
            assertions.Match.object_like(
                {
                    "PathPart": "reject",
                }
            ),
        )

    def test_performance_resource_exists(self):
        """Should have a /performance resource."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Resource",
            assertions.Match.object_like(
                {
                    "PathPart": "performance",
                }
            ),
        )

    def test_market_trends_resource_exists(self):
        """Should have a /market-trends resource."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Resource",
            assertions.Match.object_like(
                {
                    "PathPart": "market-trends",
                }
            ),
        )

    def test_market_trends_ticker_resource_exists(self):
        """Should have a /market-trends/{ticker} resource."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Resource",
            assertions.Match.object_like(
                {
                    "PathPart": "{ticker}",
                }
            ),
        )

    def test_agent_activity_resource_exists(self):
        """Should have an /agent-activity resource."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Resource",
            assertions.Match.object_like(
                {
                    "PathPart": "agent-activity",
                }
            ),
        )


class TestApiGatewayAuthorization:
    """Assert Cognito JWT authorizer is configured on all methods."""

    def test_cognito_authorizer_created(self):
        """Should create a Cognito authorizer."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::Authorizer",
            assertions.Match.object_like(
                {
                    "Type": "COGNITO_USER_POOLS",
                    "Name": "ai-stock-trading-agent-authorizer",
                    "IdentitySource": "method.request.header.Authorization",
                }
            ),
        )

    def test_all_methods_have_authorization(self):
        """All API methods (excluding OPTIONS) should have COGNITO_USER_POOLS auth."""
        template = _create_api_template()
        methods = template.find_resources("AWS::ApiGateway::Method")
        for logical_id, method in methods.items():
            http_method = method["Properties"].get("HttpMethod", "")
            # OPTIONS methods are for CORS preflight and don't require auth
            if http_method == "OPTIONS":
                continue
            auth_type = method["Properties"].get("AuthorizationType", "NONE")
            assert auth_type == "COGNITO_USER_POOLS", (
                f"Method {logical_id} ({http_method}) should use COGNITO_USER_POOLS "
                f"but uses {auth_type}"
            )


class TestApiGatewayCORS:
    """Assert CORS configuration."""

    def test_cors_options_methods_exist(self):
        """Should create OPTIONS methods for CORS preflight."""
        template = _create_api_template()
        methods = template.find_resources("AWS::ApiGateway::Method")
        options_methods = [
            lid for lid, m in methods.items()
            if m["Properties"].get("HttpMethod") == "OPTIONS"
        ]
        # At least some OPTIONS methods for CORS-enabled resources
        assert len(options_methods) > 0


class TestApiGatewayGatewayResponses:
    """Assert 401/403 gateway responses."""

    def test_unauthorized_gateway_response(self):
        """Should have a 401 UNAUTHORIZED gateway response."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::GatewayResponse",
            assertions.Match.object_like(
                {
                    "ResponseType": "UNAUTHORIZED",
                    "StatusCode": "401",
                }
            ),
        )

    def test_access_denied_gateway_response(self):
        """Should have a 403 ACCESS_DENIED gateway response."""
        template = _create_api_template()
        template.has_resource_properties(
            "AWS::ApiGateway::GatewayResponse",
            assertions.Match.object_like(
                {
                    "ResponseType": "ACCESS_DENIED",
                    "StatusCode": "403",
                }
            ),
        )


class TestApiStackSnapshot:
    """Snapshot test for the entire ApiStack template."""

    def test_api_stack_synthesizes_successfully(self):
        """ApiStack template should synthesize without errors."""
        template = _create_api_template()
        json_template = template.to_json()
        assert "Resources" in json_template
        assert len(json_template["Resources"]) > 0

    def test_expected_http_methods_count(self):
        """Should create the expected number of API methods (7 routes + OPTIONS)."""
        template = _create_api_template()
        methods = template.find_resources("AWS::ApiGateway::Method")
        # Count non-OPTIONS methods (actual routes)
        non_options = [
            m for m in methods.values()
            if m["Properties"].get("HttpMethod") != "OPTIONS"
        ]
        # 7 routes: GET portfolio, GET recommendations, POST approve,
        # POST reject, GET performance, GET market-trends/{ticker}, GET agent-activity
        assert len(non_options) == 7
