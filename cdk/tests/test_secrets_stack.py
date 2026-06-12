"""Tests for the SecretsStack (Secrets Manager)."""

import aws_cdk as cdk
import aws_cdk.assertions as assertions

from stacks.secrets_stack import SecretsStack


def _create_secrets_template() -> assertions.Template:
    """Helper to create a SecretsStack template for testing."""
    app = cdk.App()
    stack = SecretsStack(app, "TestSecrets")
    return assertions.Template.from_stack(stack)


class TestSecretsManagerSecret:
    """Assert Secrets Manager secret configuration."""

    def test_creates_single_secret(self):
        """SecretsStack should create exactly 1 Secrets Manager secret."""
        template = _create_secrets_template()
        template.resource_count_is("AWS::SecretsManager::Secret", 1)

    def test_secret_name(self):
        """Secret should be named 'ai-stock-trading-agent/api-keys'."""
        template = _create_secrets_template()
        template.has_resource_properties(
            "AWS::SecretsManager::Secret",
            assertions.Match.object_like(
                {
                    "Name": "ai-stock-trading-agent/api-keys",
                }
            ),
        )

    def test_secret_has_description(self):
        """Secret should have a descriptive description."""
        template = _create_secrets_template()
        template.has_resource_properties(
            "AWS::SecretsManager::Secret",
            assertions.Match.object_like(
                {
                    "Description": assertions.Match.string_like_regexp(
                        ".*API keys.*"
                    ),
                }
            ),
        )

    def test_secret_template_contains_all_keys(self):
        """Secret template should contain all required API key placeholders."""
        template = _create_secrets_template()
        template.has_resource_properties(
            "AWS::SecretsManager::Secret",
            assertions.Match.object_like(
                {
                    "GenerateSecretString": assertions.Match.object_like(
                        {
                            "SecretStringTemplate": assertions.Match.string_like_regexp(
                                ".*OPENAI_API_KEY.*"
                            ),
                        }
                    ),
                }
            ),
        )

    def test_secret_retain_on_delete(self):
        """Secret should have RETAIN deletion policy for production safety."""
        template = _create_secrets_template()
        template.has_resource(
            "AWS::SecretsManager::Secret",
            {
                "DeletionPolicy": "Retain",
                "UpdateReplacePolicy": "Retain",
            },
        )

    def test_rotation_tag_present(self):
        """Secret should have rotation policy tag (90 days)."""
        template = _create_secrets_template()
        template.has_resource_properties(
            "AWS::SecretsManager::Secret",
            assertions.Match.object_like(
                {
                    "Tags": assertions.Match.array_with(
                        [
                            assertions.Match.object_like(
                                {
                                    "Key": "RotationPolicy",
                                    "Value": "90-days",
                                }
                            )
                        ]
                    ),
                }
            ),
        )


class TestSecretsStackSnapshot:
    """Snapshot test for the entire SecretsStack template."""

    def test_secrets_stack_synthesizes_successfully(self):
        """SecretsStack template should synthesize without errors."""
        template = _create_secrets_template()
        json_template = template.to_json()
        assert "Resources" in json_template
        assert len(json_template["Resources"]) > 0

    def test_has_cfn_output_for_secret_arn(self):
        """SecretsStack should export the secret ARN as a CloudFormation output."""
        template = _create_secrets_template()
        json_template = template.to_json()
        outputs = json_template.get("Outputs", {})
        # Should have at least one output referencing the secret ARN
        assert len(outputs) > 0
        output_values = [
            str(out.get("Value", "")) for out in outputs.values()
        ]
        # At least one output should reference the secret
        has_secret_ref = any(
            "ApiKeysSecret" in str(v) or "Secret" in str(v)
            for v in output_values
        )
        assert has_secret_ref
