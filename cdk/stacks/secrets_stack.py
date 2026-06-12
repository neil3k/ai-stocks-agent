"""Secrets Manager stack for API keys and credentials."""

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack, Tags
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct


class SecretsStack(Stack):
    """Secrets Manager secrets for API keys and credentials.

    Creates a single secret with key-value pairs for all API keys used by
    the AI Stock Trading Agent:
    - OPENAI_API_KEY
    - ALPHA_VANTAGE_API_KEY
    - TRADING212_API_KEY
    - TRADING212_API_SECRET

    The secret is configured with a RETAIN removal policy for production safety.
    A 90-day rotation schedule is defined; however, actual rotation requires a
    custom Lambda rotation function to be attached (these are third-party API keys,
    not AWS-managed database credentials).
    """

    ROTATION_DAYS = 90

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # Single secret containing all API keys as key-value pairs.
        # After deployment, populate the secret values via the AWS Console
        # or CLI — the generated placeholder values should be replaced with
        # actual API keys.
        self._api_keys_secret = secretsmanager.Secret(
            self,
            "ApiKeysSecret",
            secret_name="ai-stock-trading-agent/api-keys",
            description=(
                "API keys for the AI Stock Trading Agent: "
                "OpenAI, Alpha Vantage, Trading 212 API Key and Secret. "
                "Rotation schedule: 90 days."
            ),
            generate_secret_string=secretsmanager.SecretStringGenerator(
                secret_string_template=(
                    "{"
                    '"OPENAI_API_KEY":"CHANGE_ME",'
                    '"ALPHA_VANTAGE_API_KEY":"CHANGE_ME",'
                    '"TRADING212_API_KEY":"CHANGE_ME",'
                    '"TRADING212_API_SECRET":"CHANGE_ME"'
                    "}"
                ),
                generate_string_key="_GENERATED_PLACEHOLDER",
                exclude_punctuation=True,
            ),
            removal_policy=RemovalPolicy.RETAIN,
        )

        # Tag the secret with rotation metadata for operational awareness.
        # Actual automatic rotation requires a Lambda rotation function.
        # When a rotation Lambda is available, attach it via:
        #   self._api_keys_secret.add_rotation_schedule(
        #       "RotationSchedule",
        #       rotation_lambda=rotation_fn,
        #       automatically_after=Duration.days(90),
        #   )
        Tags.of(self._api_keys_secret).add(
            "RotationPolicy", f"{self.ROTATION_DAYS}-days"
        )
        Tags.of(self._api_keys_secret).add("ManagedBy", "CDK")

        # CloudFormation outputs for cross-stack references
        CfnOutput(
            self,
            "ApiKeysSecretArn",
            value=self._api_keys_secret.secret_arn,
            description="ARN of the API keys secret",
            export_name="AiStockTradingAgent-ApiKeysSecretArn",
        )

    @property
    def api_keys_secret(self) -> secretsmanager.ISecret:
        """The Secrets Manager secret containing all API keys."""
        return self._api_keys_secret

    @property
    def api_keys_secret_arn(self) -> str:
        """ARN of the API keys secret for IAM policy references."""
        return self._api_keys_secret.secret_arn

    @property
    def rotation_days(self) -> int:
        """Number of days for the rotation schedule."""
        return self.ROTATION_DAYS
