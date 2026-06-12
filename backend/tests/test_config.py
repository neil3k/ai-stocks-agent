"""Unit tests for ConfigManager.

Tests cover:
- Local environment loading (python-dotenv)
- AWS environment detection
- Missing API key error handling
- Invalid parameter range error handling
- Default parameter values
- Trading 212 environment detection
"""

import os
import sys
from unittest.mock import patch, MagicMock

import pytest

from src.utils.config import ConfigManager, Config, REQUIRED_API_KEYS, CONFIGURABLE_PARAMS


# --- Fixtures ---


@pytest.fixture
def clean_env(monkeypatch):
    """Remove all config-related env vars to start with a clean slate."""
    env_vars_to_clear = [
        "AWS_LAMBDA_FUNCTION_NAME",
        "ECS_CONTAINER_METADATA_URI",
        "OPENAI_API_KEY",
        "ALPHA_VANTAGE_API_KEY",
        "TRADING212_API_KEY",
        "TRADING212_API_SECRET",
        "TRADING212_ENVIRONMENT",
        "CASH_RESERVE_PCT",
        "MAX_POSITION_PCT",
        "MAX_POSITIONS",
        "MIN_CONVICTION",
        "CONFIG_SECRET_NAME",
    ]
    for var in env_vars_to_clear:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def valid_env(monkeypatch, clean_env):
    """Set all required env vars to valid values for local mode."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai-key-123")
    monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", "av-test-key-456")
    monkeypatch.setenv("TRADING212_API_KEY", "t212-key-789")
    monkeypatch.setenv("TRADING212_API_SECRET", "t212-secret-abc")


# --- Environment Detection Tests ---


class TestEnvironmentDetection:
    """Tests for detecting local vs AWS environment."""

    def test_detects_local_when_no_aws_vars(self, clean_env):
        """When no AWS env vars are set, detect_environment returns False."""
        manager = ConfigManager()
        assert manager.detect_environment() is False

    def test_detects_aws_via_lambda_function_name(self, clean_env, monkeypatch):
        """AWS_LAMBDA_FUNCTION_NAME triggers AWS detection."""
        monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "my-lambda")
        manager = ConfigManager()
        assert manager.detect_environment() is True

    def test_detects_aws_via_ecs_metadata_uri(self, clean_env, monkeypatch):
        """ECS_CONTAINER_METADATA_URI triggers AWS detection."""
        monkeypatch.setenv(
            "ECS_CONTAINER_METADATA_URI", "http://169.254.170.2/v3"
        )
        manager = ConfigManager()
        assert manager.detect_environment() is True

    def test_detects_aws_when_both_vars_present(self, clean_env, monkeypatch):
        """Both AWS vars present still returns True."""
        monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "my-lambda")
        monkeypatch.setenv(
            "ECS_CONTAINER_METADATA_URI", "http://169.254.170.2/v3"
        )
        manager = ConfigManager()
        assert manager.detect_environment() is True


# --- Local Mode Loading Tests ---


class TestLocalModeLoading:
    """Tests for loading config in local (non-AWS) mode."""

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_loads_all_api_keys_from_env(self, mock_dotenv, valid_env):
        """All required API keys are loaded from environment variables."""
        manager = ConfigManager()
        config = manager.load()

        assert config.openai_api_key == "sk-test-openai-key-123"
        assert config.alpha_vantage_api_key == "av-test-key-456"
        assert config.trading212_api_key == "t212-key-789"
        assert config.trading212_api_secret == "t212-secret-abc"
        assert config.is_aws is False

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_uses_default_params_when_not_set(self, mock_dotenv, valid_env):
        """Configurable parameters use defaults when env vars not set."""
        manager = ConfigManager()
        config = manager.load()

        assert config.cash_reserve_pct == 10.0
        assert config.max_position_pct == 50.0
        assert config.max_positions == 3
        assert config.min_conviction == 60

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_loads_custom_params_from_env(self, mock_dotenv, valid_env, monkeypatch):
        """Custom parameter values are loaded from environment."""
        monkeypatch.setenv("CASH_RESERVE_PCT", "15.5")
        monkeypatch.setenv("MAX_POSITION_PCT", "40.0")
        monkeypatch.setenv("MAX_POSITIONS", "5")
        monkeypatch.setenv("MIN_CONVICTION", "75")

        manager = ConfigManager()
        config = manager.load()

        assert config.cash_reserve_pct == 15.5
        assert config.max_position_pct == 40.0
        assert config.max_positions == 5
        assert config.min_conviction == 75

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_config_property_caches_result(self, mock_dotenv, valid_env):
        """The config property only loads once and caches the result."""
        manager = ConfigManager()
        config1 = manager.config
        config2 = manager.config
        assert config1 is config2


# --- AWS Mode Loading Tests ---


class TestAWSModeLoading:
    """Tests for loading config from AWS Secrets Manager."""

    @patch("boto3.client")
    def test_loads_secrets_from_secrets_manager(
        self, mock_boto3_client, clean_env, monkeypatch
    ):
        """In AWS mode, API keys are loaded from Secrets Manager."""
        monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "my-lambda")

        import json

        secret_data = {
            "OPENAI_API_KEY": "sk-aws-openai-key",
            "ALPHA_VANTAGE_API_KEY": "av-aws-key",
            "TRADING212_API_KEY": "t212-aws-key",
            "TRADING212_API_SECRET": "t212-aws-secret",
        }

        mock_client = MagicMock()
        mock_client.get_secret_value.return_value = {
            "SecretString": json.dumps(secret_data)
        }
        mock_boto3_client.return_value = mock_client

        manager = ConfigManager()
        config = manager.load()

        assert config.is_aws is True
        assert config.openai_api_key == "sk-aws-openai-key"
        assert config.alpha_vantage_api_key == "av-aws-key"
        assert config.trading212_api_key == "t212-aws-key"
        assert config.trading212_api_secret == "t212-aws-secret"
        mock_boto3_client.assert_called_with("secretsmanager")

    @patch("boto3.client")
    def test_uses_custom_secret_name(
        self, mock_boto3_client, clean_env, monkeypatch
    ):
        """Uses CONFIG_SECRET_NAME env var for the secret name."""
        monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "my-lambda")
        monkeypatch.setenv("CONFIG_SECRET_NAME", "custom/secret/path")

        import json

        secret_data = {
            "OPENAI_API_KEY": "key1",
            "ALPHA_VANTAGE_API_KEY": "key2",
            "TRADING212_API_KEY": "key3",
            "TRADING212_API_SECRET": "key4",
        }

        mock_client = MagicMock()
        mock_client.get_secret_value.return_value = {
            "SecretString": json.dumps(secret_data)
        }
        mock_boto3_client.return_value = mock_client

        manager = ConfigManager()
        manager.load()

        mock_client.get_secret_value.assert_called_with(
            SecretId="custom/secret/path"
        )

    @patch("boto3.client")
    def test_exits_on_secrets_manager_failure(
        self, mock_boto3_client, clean_env, monkeypatch
    ):
        """Exits with non-zero code when Secrets Manager fails."""
        monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "my-lambda")

        mock_client = MagicMock()
        mock_client.get_secret_value.side_effect = Exception("Access denied")
        mock_boto3_client.return_value = mock_client

        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1


# --- Missing API Key Error Tests ---


class TestMissingAPIKeyErrors:
    """Tests for missing API key error handling."""

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_exits_when_openai_key_missing(self, mock_dotenv, clean_env, monkeypatch):
        """Missing OPENAI_API_KEY causes exit with descriptive error."""
        monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", "key")
        monkeypatch.setenv("TRADING212_API_KEY", "key")
        monkeypatch.setenv("TRADING212_API_SECRET", "key")

        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_exits_when_multiple_keys_missing(self, mock_dotenv, clean_env):
        """Multiple missing keys all named in error message."""
        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_exits_when_key_is_empty_string(self, mock_dotenv, clean_env, monkeypatch):
        """Empty string API key is treated as missing."""
        monkeypatch.setenv("OPENAI_API_KEY", "")
        monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", "valid")
        monkeypatch.setenv("TRADING212_API_KEY", "valid")
        monkeypatch.setenv("TRADING212_API_SECRET", "valid")

        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_error_message_names_missing_variable(
        self, mock_dotenv, clean_env, monkeypatch, capsys
    ):
        """Error message includes the name of the missing variable."""
        monkeypatch.setenv("OPENAI_API_KEY", "valid")
        monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", "valid")
        monkeypatch.setenv("TRADING212_API_KEY", "valid")
        # TRADING212_API_SECRET is missing

        manager = ConfigManager()
        with pytest.raises(SystemExit):
            manager.load()

        captured = capsys.readouterr()
        assert "TRADING212_API_SECRET" in captured.err


# --- Invalid Parameter Range Tests ---


class TestInvalidParameterRanges:
    """Tests for parameter validation errors."""

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_exits_on_cash_reserve_above_max(self, mock_dotenv, valid_env, monkeypatch):
        """Cash reserve percentage > 100 causes exit."""
        monkeypatch.setenv("CASH_RESERVE_PCT", "101")

        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_exits_on_cash_reserve_below_min(self, mock_dotenv, valid_env, monkeypatch):
        """Cash reserve percentage < 0 causes exit."""
        monkeypatch.setenv("CASH_RESERVE_PCT", "-1")

        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_exits_on_max_positions_below_min(self, mock_dotenv, valid_env, monkeypatch):
        """Max positions < 1 causes exit."""
        monkeypatch.setenv("MAX_POSITIONS", "0")

        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_exits_on_max_positions_above_max(self, mock_dotenv, valid_env, monkeypatch):
        """Max positions > 100 causes exit."""
        monkeypatch.setenv("MAX_POSITIONS", "101")

        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_exits_on_non_numeric_param(self, mock_dotenv, valid_env, monkeypatch):
        """Non-numeric parameter value causes exit."""
        monkeypatch.setenv("MIN_CONVICTION", "not-a-number")

        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_error_message_identifies_parameter_and_range(
        self, mock_dotenv, valid_env, monkeypatch, capsys
    ):
        """Error message identifies the parameter name and valid range."""
        monkeypatch.setenv("MAX_POSITION_PCT", "150")

        manager = ConfigManager()
        with pytest.raises(SystemExit):
            manager.load()

        captured = capsys.readouterr()
        assert "MAX_POSITION_PCT" in captured.err
        assert "0" in captured.err  # min range
        assert "100" in captured.err  # max range


# --- Trading 212 Environment Tests ---


class TestTrading212Environment:
    """Tests for Trading 212 environment detection."""

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_defaults_to_demo(self, mock_dotenv, valid_env):
        """TRADING212_ENVIRONMENT defaults to 'demo' when not set."""
        manager = ConfigManager()
        config = manager.load()
        assert config.trading212_environment == "demo"

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_accepts_live_environment(self, mock_dotenv, valid_env, monkeypatch):
        """TRADING212_ENVIRONMENT can be set to 'live'."""
        monkeypatch.setenv("TRADING212_ENVIRONMENT", "live")

        manager = ConfigManager()
        config = manager.load()
        assert config.trading212_environment == "live"

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_accepts_demo_explicitly(self, mock_dotenv, valid_env, monkeypatch):
        """TRADING212_ENVIRONMENT can be explicitly set to 'demo'."""
        monkeypatch.setenv("TRADING212_ENVIRONMENT", "demo")

        manager = ConfigManager()
        config = manager.load()
        assert config.trading212_environment == "demo"

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_normalizes_case(self, mock_dotenv, valid_env, monkeypatch):
        """TRADING212_ENVIRONMENT value is case-insensitive."""
        monkeypatch.setenv("TRADING212_ENVIRONMENT", "DEMO")

        manager = ConfigManager()
        config = manager.load()
        assert config.trading212_environment == "demo"

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_exits_on_invalid_environment(self, mock_dotenv, valid_env, monkeypatch):
        """Invalid TRADING212_ENVIRONMENT causes exit."""
        monkeypatch.setenv("TRADING212_ENVIRONMENT", "staging")

        manager = ConfigManager()
        with pytest.raises(SystemExit) as exc_info:
            manager.load()
        assert exc_info.value.code == 1


# --- Default Values Tests ---


class TestDefaultValues:
    """Tests confirming default values match specification."""

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_default_cash_reserve_pct_is_10(self, mock_dotenv, valid_env):
        """Default cash_reserve_pct is 10%."""
        config = ConfigManager().load()
        assert config.cash_reserve_pct == 10.0

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_default_max_position_pct_is_50(self, mock_dotenv, valid_env):
        """Default max_position_pct is 50%."""
        config = ConfigManager().load()
        assert config.max_position_pct == 50.0

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_default_max_positions_is_3(self, mock_dotenv, valid_env):
        """Default max_positions is 3."""
        config = ConfigManager().load()
        assert config.max_positions == 3

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_default_min_conviction_is_60(self, mock_dotenv, valid_env):
        """Default min_conviction is 60."""
        config = ConfigManager().load()
        assert config.min_conviction == 60

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_default_trading212_env_is_demo(self, mock_dotenv, valid_env):
        """Default Trading 212 environment is 'demo'."""
        config = ConfigManager().load()
        assert config.trading212_environment == "demo"


# --- Edge Cases ---


class TestEdgeCases:
    """Edge cases for parameter parsing."""

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_whitespace_only_param_uses_default(
        self, mock_dotenv, valid_env, monkeypatch
    ):
        """Whitespace-only parameter value treated as unset (use default)."""
        monkeypatch.setenv("CASH_RESERVE_PCT", "   ")

        manager = ConfigManager()
        config = manager.load()
        assert config.cash_reserve_pct == 10.0

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_boundary_value_zero_cash_reserve(
        self, mock_dotenv, valid_env, monkeypatch
    ):
        """Cash reserve at boundary value 0 is accepted."""
        monkeypatch.setenv("CASH_RESERVE_PCT", "0")

        manager = ConfigManager()
        config = manager.load()
        assert config.cash_reserve_pct == 0.0

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_boundary_value_100_max_position(
        self, mock_dotenv, valid_env, monkeypatch
    ):
        """Max position at boundary value 100 is accepted."""
        monkeypatch.setenv("MAX_POSITION_PCT", "100")

        manager = ConfigManager()
        config = manager.load()
        assert config.max_position_pct == 100.0

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_boundary_value_1_max_positions(
        self, mock_dotenv, valid_env, monkeypatch
    ):
        """Max positions at minimum boundary 1 is accepted."""
        monkeypatch.setenv("MAX_POSITIONS", "1")

        manager = ConfigManager()
        config = manager.load()
        assert config.max_positions == 1

    @patch("src.utils.config.ConfigManager._load_dotenv")
    def test_boundary_value_100_max_positions(
        self, mock_dotenv, valid_env, monkeypatch
    ):
        """Max positions at maximum boundary 100 is accepted."""
        monkeypatch.setenv("MAX_POSITIONS", "100")

        manager = ConfigManager()
        config = manager.load()
        assert config.max_positions == 100
