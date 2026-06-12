"""Authentication stack: Cognito User Pool and App Client."""

from aws_cdk import Duration, RemovalPolicy, Stack
from aws_cdk import aws_cognito as cognito
from constructs import Construct


class AuthStack(Stack):
    """Cognito User Pool and App Client for authentication.

    Creates:
    - Cognito User Pool with strict password policy
    - Advanced security mode (ENFORCED) for account lockout protection
    - App client configured for SPA (no secret, USER_PASSWORD_AUTH + USER_SRP_AUTH)
    - Token expiry: 1 hour access/ID, 30 days refresh

    Requirements: 16.1, 16.2, 16.4, 16.5
    """

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # Cognito User Pool with password policy and security settings
        self._user_pool = cognito.UserPool(
            self,
            "UserPool",
            user_pool_name="ai-stock-trading-agent-users",
            # Disable self-sign-up: single user created by admin (Req 16.1)
            self_sign_up_enabled=False,
            # Sign-in configuration
            sign_in_aliases=cognito.SignInAliases(
                email=True,
                username=True,
            ),
            # Password policy (Req 16.5 - min 8, uppercase, lowercase, number, special)
            password_policy=cognito.PasswordPolicy(
                min_length=8,
                require_uppercase=True,
                require_lowercase=True,
                require_digits=True,
                require_symbols=True,
            ),
            # Account recovery via email
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            # Advanced security mode ENFORCED for adaptive authentication
            # This enables risk-based responses including account lockout
            # after repeated failed login attempts (Req 16.5)
            advanced_security_mode=cognito.AdvancedSecurityMode.ENFORCED,
            # Removal policy for development - retain in production
            removal_policy=RemovalPolicy.DESTROY,
        )

        # App client for the frontend SPA (Req 16.2, 16.4)
        self._user_pool_client = self._user_pool.add_client(
            "WebAppClient",
            user_pool_client_name="ai-stock-trading-agent-web",
            # No client secret for SPA (public client)
            generate_secret=False,
            # Auth flows: USER_SRP_AUTH for secure remote password protocol,
            # REFRESH_TOKEN_AUTH for token renewal (Req 16.4)
            auth_flows=cognito.AuthFlow(
                user_srp=True,
            ),
            # Token validity configuration (Req 16.2)
            # Access token: 1 hour
            access_token_validity=Duration.hours(1),
            # ID token: 1 hour
            id_token_validity=Duration.hours(1),
            # Refresh token: 30 days
            refresh_token_validity=Duration.days(30),
            # Prevent user existence errors from leaking user info
            prevent_user_existence_errors=True,
            # Supported OAuth flows for hosted UI (Req 16.4)
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(
                    authorization_code_grant=True,
                    implicit_code_grant=False,
                ),
                scopes=[
                    cognito.OAuthScope.OPENID,
                    cognito.OAuthScope.EMAIL,
                    cognito.OAuthScope.PROFILE,
                ],
            ),
        )

    @property
    def user_pool(self) -> cognito.UserPool:
        """The Cognito User Pool resource."""
        return self._user_pool

    @property
    def user_pool_client(self) -> cognito.UserPoolClient:
        """The Cognito User Pool App Client for the frontend."""
        return self._user_pool_client
