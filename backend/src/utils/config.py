"""Configuration management for the AI Stock Trading Agent.

Handles environment detection, API key loading, and parameter validation.
- Local mode: loads from .env via python-dotenv
- AWS mode: loads from Secrets Manager via boto3
"""

import os
import sys
from dataclasses import dataclass, field
from typing import Optional


# Required API key environment variable names
REQUIRED_API_KEYS = [
    "OPENAI_API_KEY",
    "ALPHA_VANTAGE_API_KEY",
    "TRADING212_API_KEY",
    "TRADING212_API_SECRET",
]

# Configurable parameter definitions: (name, default, min, max, type)
CONFIGURABLE_PARAMS = {
    "CASH_RESERVE_PCT": {"default": 10.0, "min": 0.0, "max": 100.0, "type": float},
    "MAX_POSITION_PCT": {"default": 50.0, "min": 0.0, "max": 100.0, "type": float},
    "MAX_POSITIONS": {"default": 3, "min": 1, "max": 100, "type": int},
    "MIN_CONVICTION": {"default": 60, "min": 0, "max": 100, "type": int},
}


@dataclass
class Config:
    """Immutable configuration object holding all validated settings."""

    # Environment
    is_aws: bool = False
    trading212_environment: str = "demo"

    # API keys
    openai_api_key: str = ""
    alpha_vantage_api_key: str = ""
    trading212_api_key: str = ""
    trading212_api_secret: str = ""

    # Configurable parameters
    cash_reserve_pct: float = 10.0
    max_position_pct: float = 50.0
    max_positions: int = 3
    min_conviction: int = 60


class ConfigManager:
    """Manages configuration loading and validation.

    Detects execution environment (local vs AWS) and loads secrets
    from the appropriate source. Validates all parameters and exits
    with a non-zero code on failure.
    """

    def __init__(self) -> None:
        self._config: Optional[Config] = None

    @property
    def config(self) -> Config:
        """Return the loaded configuration, loading it if necessary."""
        if self._config is None:
            self._config = self.load()
        return self._config

    def detect_environment(self) -> bool:
        """Detect whether running in AWS (Lambda or ECS).

        Returns True if AWS environment is detected via
        AWS_LAMBDA_FUNCTION_NAME or ECS_CONTAINER_METADATA_URI.
        """
        return bool(
            os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
            or os.environ.get("ECS_CONTAINER_METADATA_URI")
        )

    def load(self) -> Config:
        """Load and validate all configuration.

        Exits with sys.exit(1) and a descriptive error message if
        validation fails.
        """
        is_aws = self.detect_environment()

        if is_aws:
            secrets = self._load_from_secrets_manager()
        else:
            self._load_dotenv()
            secrets = self._load_from_env()

        # Validate required API keys
        self._validate_api_keys(secrets)

        # Load and validate configurable parameters
        params = self._load_params()

        # Determine Trading 212 environment
        trading212_env = self._get_trading212_environment()

        return Config(
            is_aws=is_aws,
            trading212_environment=trading212_env,
            openai_api_key=secrets["OPENAI_API_KEY"],
            alpha_vantage_api_key=secrets["ALPHA_VANTAGE_API_KEY"],
            trading212_api_key=secrets["TRADING212_API_KEY"],
            trading212_api_secret=secrets["TRADING212_API_SECRET"],
            cash_reserve_pct=params["CASH_RESERVE_PCT"],
            max_position_pct=params["MAX_POSITION_PCT"],
            max_positions=params["MAX_POSITIONS"],
            min_conviction=params["MIN_CONVICTION"],
        )

    def _load_dotenv(self) -> None:
        """Load .env file using python-dotenv in local mode."""
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:
            _exit_with_error(
                "python-dotenv is required in local mode but not installed. "
                "Install it with: pip install python-dotenv"
            )

    def _load_from_env(self) -> dict[str, str]:
        """Load API keys from environment variables (local mode)."""
        secrets: dict[str, str] = {}
        for key in REQUIRED_API_KEYS:
            value = os.environ.get(key, "")
            secrets[key] = value
        return secrets

    def _load_from_secrets_manager(self) -> dict[str, str]:
        """Load API keys from AWS Secrets Manager (production mode)."""
        import json

        try:
            import boto3
        except ImportError:
            _exit_with_error(
                "boto3 is required in AWS mode but not installed. "
                "Install it with: pip install boto3"
            )

        secret_name = os.environ.get(
            "CONFIG_SECRET_NAME", "ai-stock-trading-agent/api-keys"
        )

        try:
            client = boto3.client("secretsmanager")
            response = client.get_secret_value(SecretId=secret_name)
            secret_string = response["SecretString"]
            secrets = json.loads(secret_string)
        except Exception as e:
            _exit_with_error(
                f"Failed to load secrets from AWS Secrets Manager "
                f"(secret: {secret_name}): {e}"
            )

        # Map secrets to expected keys
        result: dict[str, str] = {}
        for key in REQUIRED_API_KEYS:
            result[key] = secrets.get(key, "")
        return result

    def _validate_api_keys(self, secrets: dict[str, str]) -> None:
        """Validate that all required API keys are present and non-empty."""
        missing = [key for key in REQUIRED_API_KEYS if not secrets.get(key)]
        if missing:
            missing_list = ", ".join(missing)
            _exit_with_error(
                f"Missing required API key(s): {missing_list}. "
                f"Set these environment variables or add them to your .env file."
            )

    def _load_params(self) -> dict[str, float | int]:
        """Load and validate configurable parameters from environment."""
        params: dict[str, float | int] = {}

        for name, spec in CONFIGURABLE_PARAMS.items():
            raw_value = os.environ.get(name)

            if raw_value is None or raw_value.strip() == "":
                params[name] = spec["default"]
                continue

            # Parse value
            try:
                parsed = spec["type"](raw_value)
            except (ValueError, TypeError):
                _exit_with_error(
                    f"Invalid value for parameter '{name}': '{raw_value}' "
                    f"is not a valid {spec['type'].__name__}. "
                    f"Expected a number in range [{spec['min']}, {spec['max']}]."
                )

            # Validate range
            if parsed < spec["min"] or parsed > spec["max"]:
                _exit_with_error(
                    f"Parameter '{name}' value {parsed} is out of range. "
                    f"Acceptable range: [{spec['min']}, {spec['max']}]."
                )

            params[name] = parsed

        return params

    def _get_trading212_environment(self) -> str:
        """Determine Trading 212 environment, defaulting to 'demo'."""
        env = os.environ.get("TRADING212_ENVIRONMENT", "demo").strip().lower()
        if env not in ("demo", "live"):
            _exit_with_error(
                f"Invalid TRADING212_ENVIRONMENT value: '{env}'. "
                f"Must be 'demo' or 'live'."
            )
        return env


def _exit_with_error(message: str) -> None:
    """Print error message to stderr and exit with non-zero code."""
    print(f"Configuration Error: {message}", file=sys.stderr)
    sys.exit(1)
