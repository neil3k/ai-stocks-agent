"""Tests for the AuthStack (Cognito User Pool and App Client)."""

import aws_cdk as cdk
import aws_cdk.assertions as assertions

from stacks.auth_stack import AuthStack


def _create_auth_template() -> assertions.Template:
    """Helper to create an AuthStack template for testing."""
    app = cdk.App()
    stack = AuthStack(app, "TestAuth")
    return assertions.Template.from_stack(stack)


class TestCognitoUserPool:
    """Assert Cognito User Pool configuration."""

    def test_creates_user_pool(self):
        """AuthStack should create a Cognito User Pool."""
        template = _create_auth_template()
        template.resource_count_is("AWS::Cognito::UserPool", 1)

    def test_self_signup_disabled(self):
        """User pool should have self-sign-up disabled (single user)."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPool",
            assertions.Match.object_like(
                {
                    "AdminCreateUserConfig": {
                        "AllowAdminCreateUserOnly": True,
                    },
                }
            ),
        )

    def test_password_policy_min_length(self):
        """User pool password policy should require minimum 8 characters."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPool",
            assertions.Match.object_like(
                {
                    "Policies": {
                        "PasswordPolicy": assertions.Match.object_like(
                            {
                                "MinimumLength": 8,
                            }
                        )
                    }
                }
            ),
        )

    def test_password_policy_requires_uppercase(self):
        """User pool password policy should require uppercase."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPool",
            assertions.Match.object_like(
                {
                    "Policies": {
                        "PasswordPolicy": assertions.Match.object_like(
                            {
                                "RequireUppercase": True,
                            }
                        )
                    }
                }
            ),
        )

    def test_password_policy_requires_lowercase(self):
        """User pool password policy should require lowercase."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPool",
            assertions.Match.object_like(
                {
                    "Policies": {
                        "PasswordPolicy": assertions.Match.object_like(
                            {
                                "RequireLowercase": True,
                            }
                        )
                    }
                }
            ),
        )

    def test_password_policy_requires_numbers(self):
        """User pool password policy should require numbers."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPool",
            assertions.Match.object_like(
                {
                    "Policies": {
                        "PasswordPolicy": assertions.Match.object_like(
                            {
                                "RequireNumbers": True,
                            }
                        )
                    }
                }
            ),
        )

    def test_password_policy_requires_symbols(self):
        """User pool password policy should require symbols."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPool",
            assertions.Match.object_like(
                {
                    "Policies": {
                        "PasswordPolicy": assertions.Match.object_like(
                            {
                                "RequireSymbols": True,
                            }
                        )
                    }
                }
            ),
        )

    def test_advanced_security_mode_enforced(self):
        """User pool should have advanced security mode ENFORCED."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPool",
            assertions.Match.object_like(
                {
                    "UserPoolAddOns": {
                        "AdvancedSecurityMode": "ENFORCED",
                    }
                }
            ),
        )


class TestCognitoUserPoolClient:
    """Assert Cognito User Pool App Client configuration."""

    def test_creates_user_pool_client(self):
        """AuthStack should create a Cognito User Pool Client."""
        template = _create_auth_template()
        template.resource_count_is("AWS::Cognito::UserPoolClient", 1)

    def test_no_client_secret(self):
        """App client should not generate a secret (public SPA client)."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPoolClient",
            assertions.Match.object_like(
                {
                    "GenerateSecret": False,
                }
            ),
        )

    def test_access_token_validity_one_hour(self):
        """Access token should be valid for 1 hour (60 minutes)."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPoolClient",
            assertions.Match.object_like(
                {
                    "AccessTokenValidity": 60,
                }
            ),
        )

    def test_id_token_validity_one_hour(self):
        """ID token should be valid for 1 hour (60 minutes)."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPoolClient",
            assertions.Match.object_like(
                {
                    "IdTokenValidity": 60,
                }
            ),
        )

    def test_refresh_token_validity_30_days(self):
        """Refresh token should be valid for 30 days (43200 minutes)."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPoolClient",
            assertions.Match.object_like(
                {
                    "RefreshTokenValidity": 43200,
                    "TokenValidityUnits": assertions.Match.object_like(
                        {
                            "RefreshToken": "minutes",
                        }
                    ),
                }
            ),
        )

    def test_auth_flows_configured(self):
        """App client should support USER_SRP_AUTH and REFRESH_TOKEN_AUTH."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPoolClient",
            assertions.Match.object_like(
                {
                    "ExplicitAuthFlows": assertions.Match.array_with(
                        [
                            "ALLOW_USER_SRP_AUTH",
                            "ALLOW_REFRESH_TOKEN_AUTH",
                        ]
                    ),
                }
            ),
        )

    def test_prevent_user_existence_errors(self):
        """App client should prevent user existence errors."""
        template = _create_auth_template()
        template.has_resource_properties(
            "AWS::Cognito::UserPoolClient",
            assertions.Match.object_like(
                {
                    "PreventUserExistenceErrors": "ENABLED",
                }
            ),
        )


class TestAuthStackSnapshot:
    """Snapshot test for the entire AuthStack template."""

    def test_auth_stack_synthesizes_successfully(self):
        """AuthStack template should synthesize without errors."""
        template = _create_auth_template()
        json_template = template.to_json()
        assert "Resources" in json_template
        assert len(json_template["Resources"]) > 0

    def test_only_cognito_resources_created(self):
        """AuthStack should only create Cognito-related resources."""
        template = _create_auth_template()
        json_template = template.to_json()
        for _logical_id, resource in json_template["Resources"].items():
            resource_type = resource["Type"]
            assert resource_type.startswith("AWS::Cognito::"), (
                f"Unexpected resource type {resource_type} in AuthStack"
            )
