"""API Gateway stack: REST API with Cognito JWT authorizer and CORS."""

from aws_cdk import CfnOutput, Duration, Stack
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_cognito as cognito
from constructs import Construct


class ApiStack(Stack):
    """API Gateway REST API with Cognito JWT authorizer.

    Creates:
    - REST API with Cognito JWT authorizer on all routes
    - Routes:
        - GET /portfolio
        - GET /recommendations
        - POST /recommendations/{id}/approve
        - POST /recommendations/{id}/reject
        - GET /performance
        - GET /market-trends/{ticker}
        - GET /agent-activity
    - CORS configuration (allow only CloudFront domain from frontend_stack)
    - 401/403 Gateway Responses for auth failures

    Requirements: 15.2, 18.1, 18.2, 18.10
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        auth_stack,
        compute_stack,
        frontend_stack,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # Resolve the CloudFront domain for CORS origin
        cloudfront_domain = f"https://{frontend_stack.distribution.distribution_domain_name}"

        # Create Cognito JWT authorizer using the auth_stack user pool
        cognito_authorizer = apigw.CognitoUserPoolsAuthorizer(
            self,
            "CognitoAuthorizer",
            cognito_user_pools=[auth_stack.user_pool],
            authorizer_name="ai-stock-trading-agent-authorizer",
            identity_source="method.request.header.Authorization",
        )

        # Create REST API
        self._api = apigw.RestApi(
            self,
            "RestApi",
            rest_api_name="ai-stock-trading-agent-api",
            description="AI Stock Trading Agent REST API",
            deploy_options=apigw.StageOptions(
                stage_name="prod",
                throttling_rate_limit=100,
                throttling_burst_limit=200,
            ),
            # Default CORS configuration for all resources
            default_cors_preflight_options=apigw.CorsOptions(
                allow_origins=[cloudfront_domain],
                allow_methods=["GET", "POST", "OPTIONS"],
                allow_headers=["Authorization", "Content-Type"],
                max_age=Duration.hours(1),
            ),
        )

        # Configure Gateway Responses for auth failures (Req 18.2, 18.10)
        self._api.add_gateway_response(
            "Unauthorized",
            type=apigw.ResponseType.UNAUTHORIZED,
            status_code="401",
            response_headers={
                "Access-Control-Allow-Origin": f"'{cloudfront_domain}'",
            },
            templates={
                "application/json": '{"error": "UNAUTHORIZED", "message": "Missing or invalid authentication token"}',
            },
        )

        self._api.add_gateway_response(
            "AccessDenied",
            type=apigw.ResponseType.ACCESS_DENIED,
            status_code="403",
            response_headers={
                "Access-Control-Allow-Origin": f"'{cloudfront_domain}'",
            },
            templates={
                "application/json": '{"error": "FORBIDDEN", "message": "Insufficient permissions"}',
            },
        )

        # --- Route: GET /portfolio ---
        portfolio_resource = self._api.root.add_resource("portfolio")
        portfolio_resource.add_method(
            "GET",
            apigw.LambdaIntegration(
                compute_stack.api_portfolio_fn,
                proxy=True,
            ),
            authorization_type=apigw.AuthorizationType.COGNITO,
            authorizer=cognito_authorizer,
        )

        # --- Route: GET /recommendations ---
        recommendations_resource = self._api.root.add_resource("recommendations")
        recommendations_resource.add_method(
            "GET",
            apigw.LambdaIntegration(
                compute_stack.api_recommendations_fn,
                proxy=True,
            ),
            authorization_type=apigw.AuthorizationType.COGNITO,
            authorizer=cognito_authorizer,
        )

        # --- Route: POST /recommendations/{id}/approve ---
        recommendation_id_resource = recommendations_resource.add_resource("{id}")
        approve_resource = recommendation_id_resource.add_resource("approve")
        approve_resource.add_method(
            "POST",
            apigw.LambdaIntegration(
                compute_stack.api_approve_fn,
                proxy=True,
            ),
            authorization_type=apigw.AuthorizationType.COGNITO,
            authorizer=cognito_authorizer,
        )

        # --- Route: POST /recommendations/{id}/reject ---
        reject_resource = recommendation_id_resource.add_resource("reject")
        reject_resource.add_method(
            "POST",
            apigw.LambdaIntegration(
                compute_stack.api_reject_fn,
                proxy=True,
            ),
            authorization_type=apigw.AuthorizationType.COGNITO,
            authorizer=cognito_authorizer,
        )

        # --- Route: GET /performance ---
        performance_resource = self._api.root.add_resource("performance")
        performance_resource.add_method(
            "GET",
            apigw.LambdaIntegration(
                compute_stack.api_performance_fn,
                proxy=True,
            ),
            authorization_type=apigw.AuthorizationType.COGNITO,
            authorizer=cognito_authorizer,
        )

        # --- Route: GET /market-trends/{ticker} ---
        market_trends_resource = self._api.root.add_resource("market-trends")
        market_trends_ticker_resource = market_trends_resource.add_resource("{ticker}")
        market_trends_ticker_resource.add_method(
            "GET",
            apigw.LambdaIntegration(
                compute_stack.api_market_trends_fn,
                proxy=True,
            ),
            authorization_type=apigw.AuthorizationType.COGNITO,
            authorizer=cognito_authorizer,
        )

        # --- Route: GET /agent-activity ---
        agent_activity_resource = self._api.root.add_resource("agent-activity")
        agent_activity_resource.add_method(
            "GET",
            apigw.LambdaIntegration(
                compute_stack.api_agent_activity_fn,
                proxy=True,
            ),
            authorization_type=apigw.AuthorizationType.COGNITO,
            authorizer=cognito_authorizer,
        )

        # --- Outputs ---
        CfnOutput(
            self,
            "ApiUrl",
            value=self._api.url,
            description="API Gateway endpoint URL",
        )

        CfnOutput(
            self,
            "ApiId",
            value=self._api.rest_api_id,
            description="API Gateway REST API ID",
        )

    @property
    def api(self) -> apigw.RestApi:
        """The REST API Gateway resource."""
        return self._api

    @property
    def api_url(self) -> str:
        """The URL of the deployed API."""
        return self._api.url
