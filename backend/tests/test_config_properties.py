"""Property-based tests for ConfigManager configuration validation.

**Validates: Requirements 10.4, 10.5, 10.7**

Property 17: Configuration validation
- For any randomly generated configuration values:
  1. If all API keys are present AND all parameters are within valid ranges,
     THEN ConfigManager SHALL load successfully and return a Config with those values.
  2. If any required API key is missing (empty string),
     THEN ConfigManager SHALL exit with code 1.
  3. If any parameter is outside its valid range,
     THEN ConfigManager SHALL exit with code 1.
"""

import os
from unittest.mock import patch

import pytest
from hypothesis import given, assume, settings, HealthCheck
from hypothesis import strategies as st

from src.utils.config import ConfigManager, Config, REQUIRED_API_KEYS, CONFIGURABLE_PARAMS


# --- Hypothesis Strategies ---

# Non-empty strings for valid API keys (at least 1 char, printable, no whitespace-only)
valid_api_key_st = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P", "S")),
    min_size=1,
    max_size=50,
).filter(lambda s: s.strip() != "")

# Valid ranges for configurable parameters
valid_cash_reserve_pct_st = st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False)
valid_max_position_pct_st = st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False)
valid_max_positions_st = st.integers(min_value=1, max_value=100)
valid_min_conviction_st = st.integers(min_value=0, max_value=100)

# Out-of-range strategies for invalid cases
out_of_range_cash_reserve_st = st.one_of(
    st.floats(max_value=-0.01, allow_nan=False, allow_infinity=False).filter(lambda x: x < 0),
    st.floats(min_value=100.01, max_value=1e6, allow_nan=False, allow_infinity=False),
)
out_of_range_max_position_st = st.one_of(
    st.floats(max_value=-0.01, allow_nan=False, allow_infinity=False).filter(lambda x: x < 0),
    st.floats(min_value=100.01, max_value=1e6, allow_nan=False, allow_infinity=False),
)
out_of_range_max_positions_st = st.one_of(
    st.integers(max_value=0),
    st.integers(min_value=101, max_value=10000),
)
out_of_range_min_conviction_st = st.one_of(
    st.integers(max_value=-1),
    st.integers(min_value=101, max_value=10000),
)


# --- Helper ---

def _set_valid_api_keys(monkeypatch, keys: dict[str, str]) -> None:
    """Set API key environment variables."""
    for name, value in keys.items():
        monkeypatch.setenv(name, value)


def _clear_config_env(monkeypatch) -> None:
    """Clear all config-related environment variables."""
    env_vars = [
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
    ]
    for var in env_vars:
        monkeypatch.delenv(var, raising=False)


# --- Property Tests ---


class TestConfigValidationProperty:
    """Property 17: Configuration validation.

    **Validates: Requirements 10.4, 10.5, 10.7**
    """

    @given(
        openai_key=valid_api_key_st,
        alpha_vantage_key=valid_api_key_st,
        trading212_key=valid_api_key_st,
        trading212_secret=valid_api_key_st,
        cash_reserve_pct=valid_cash_reserve_pct_st,
        max_position_pct=valid_max_position_pct_st,
        max_positions=valid_max_positions_st,
        min_conviction=valid_min_conviction_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_valid_config_loads_successfully(
        self,
        monkeypatch,
        openai_key,
        alpha_vantage_key,
        trading212_key,
        trading212_secret,
        cash_reserve_pct,
        max_position_pct,
        max_positions,
        min_conviction,
    ):
        """For any valid API keys and in-range parameters, ConfigManager loads successfully.

        **Validates: Requirements 10.4**
        """
        _clear_config_env(monkeypatch)

        # Set valid API keys
        monkeypatch.setenv("OPENAI_API_KEY", openai_key)
        monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", alpha_vantage_key)
        monkeypatch.setenv("TRADING212_API_KEY", trading212_key)
        monkeypatch.setenv("TRADING212_API_SECRET", trading212_secret)

        # Set valid parameters
        monkeypatch.setenv("CASH_RESERVE_PCT", str(cash_reserve_pct))
        monkeypatch.setenv("MAX_POSITION_PCT", str(max_position_pct))
        monkeypatch.setenv("MAX_POSITIONS", str(max_positions))
        monkeypatch.setenv("MIN_CONVICTION", str(min_conviction))

        with patch.object(ConfigManager, "_load_dotenv"):
            manager = ConfigManager()
            config = manager.load()

        # Verify config loaded successfully with correct values
        assert isinstance(config, Config)
        assert config.openai_api_key == openai_key
        assert config.alpha_vantage_api_key == alpha_vantage_key
        assert config.trading212_api_key == trading212_key
        assert config.trading212_api_secret == trading212_secret
        assert config.cash_reserve_pct == pytest.approx(cash_reserve_pct)
        assert config.max_position_pct == pytest.approx(max_position_pct)
        assert config.max_positions == max_positions
        assert config.min_conviction == min_conviction

    @given(
        missing_key_index=st.integers(min_value=0, max_value=len(REQUIRED_API_KEYS) - 1),
        openai_key=valid_api_key_st,
        alpha_vantage_key=valid_api_key_st,
        trading212_key=valid_api_key_st,
        trading212_secret=valid_api_key_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_missing_api_key_exits_with_code_1(
        self,
        monkeypatch,
        missing_key_index,
        openai_key,
        alpha_vantage_key,
        trading212_key,
        trading212_secret,
    ):
        """If any required API key is missing (empty), ConfigManager exits with code 1.

        **Validates: Requirements 10.5**
        """
        _clear_config_env(monkeypatch)

        # Build keys dict with all valid values
        keys = {
            "OPENAI_API_KEY": openai_key,
            "ALPHA_VANTAGE_API_KEY": alpha_vantage_key,
            "TRADING212_API_KEY": trading212_key,
            "TRADING212_API_SECRET": trading212_secret,
        }

        # Make one key empty (missing)
        missing_key_name = REQUIRED_API_KEYS[missing_key_index]
        keys[missing_key_name] = ""

        # Set all env vars
        for name, value in keys.items():
            monkeypatch.setenv(name, value)

        with patch.object(ConfigManager, "_load_dotenv"):
            manager = ConfigManager()
            with pytest.raises(SystemExit) as exc_info:
                manager.load()
            assert exc_info.value.code == 1

    @given(
        cash_reserve_pct=out_of_range_cash_reserve_st,
        openai_key=valid_api_key_st,
        alpha_vantage_key=valid_api_key_st,
        trading212_key=valid_api_key_st,
        trading212_secret=valid_api_key_st,
    )
    @settings(max_examples=50, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_out_of_range_cash_reserve_exits_with_code_1(
        self,
        monkeypatch,
        cash_reserve_pct,
        openai_key,
        alpha_vantage_key,
        trading212_key,
        trading212_secret,
    ):
        """If cash_reserve_pct is outside [0, 100], ConfigManager exits with code 1.

        **Validates: Requirements 10.7**
        """
        _clear_config_env(monkeypatch)

        monkeypatch.setenv("OPENAI_API_KEY", openai_key)
        monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", alpha_vantage_key)
        monkeypatch.setenv("TRADING212_API_KEY", trading212_key)
        monkeypatch.setenv("TRADING212_API_SECRET", trading212_secret)
        monkeypatch.setenv("CASH_RESERVE_PCT", str(cash_reserve_pct))

        with patch.object(ConfigManager, "_load_dotenv"):
            manager = ConfigManager()
            with pytest.raises(SystemExit) as exc_info:
                manager.load()
            assert exc_info.value.code == 1

    @given(
        max_position_pct=out_of_range_max_position_st,
        openai_key=valid_api_key_st,
        alpha_vantage_key=valid_api_key_st,
        trading212_key=valid_api_key_st,
        trading212_secret=valid_api_key_st,
    )
    @settings(max_examples=50, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_out_of_range_max_position_exits_with_code_1(
        self,
        monkeypatch,
        max_position_pct,
        openai_key,
        alpha_vantage_key,
        trading212_key,
        trading212_secret,
    ):
        """If max_position_pct is outside [0, 100], ConfigManager exits with code 1.

        **Validates: Requirements 10.7**
        """
        _clear_config_env(monkeypatch)

        monkeypatch.setenv("OPENAI_API_KEY", openai_key)
        monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", alpha_vantage_key)
        monkeypatch.setenv("TRADING212_API_KEY", trading212_key)
        monkeypatch.setenv("TRADING212_API_SECRET", trading212_secret)
        monkeypatch.setenv("MAX_POSITION_PCT", str(max_position_pct))

        with patch.object(ConfigManager, "_load_dotenv"):
            manager = ConfigManager()
            with pytest.raises(SystemExit) as exc_info:
                manager.load()
            assert exc_info.value.code == 1

    @given(
        max_positions=out_of_range_max_positions_st,
        openai_key=valid_api_key_st,
        alpha_vantage_key=valid_api_key_st,
        trading212_key=valid_api_key_st,
        trading212_secret=valid_api_key_st,
    )
    @settings(max_examples=50, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_out_of_range_max_positions_exits_with_code_1(
        self,
        monkeypatch,
        max_positions,
        openai_key,
        alpha_vantage_key,
        trading212_key,
        trading212_secret,
    ):
        """If max_positions is outside [1, 100], ConfigManager exits with code 1.

        **Validates: Requirements 10.7**
        """
        _clear_config_env(monkeypatch)

        monkeypatch.setenv("OPENAI_API_KEY", openai_key)
        monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", alpha_vantage_key)
        monkeypatch.setenv("TRADING212_API_KEY", trading212_key)
        monkeypatch.setenv("TRADING212_API_SECRET", trading212_secret)
        monkeypatch.setenv("MAX_POSITIONS", str(max_positions))

        with patch.object(ConfigManager, "_load_dotenv"):
            manager = ConfigManager()
            with pytest.raises(SystemExit) as exc_info:
                manager.load()
            assert exc_info.value.code == 1

    @given(
        min_conviction=out_of_range_min_conviction_st,
        openai_key=valid_api_key_st,
        alpha_vantage_key=valid_api_key_st,
        trading212_key=valid_api_key_st,
        trading212_secret=valid_api_key_st,
    )
    @settings(max_examples=50, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_out_of_range_min_conviction_exits_with_code_1(
        self,
        monkeypatch,
        min_conviction,
        openai_key,
        alpha_vantage_key,
        trading212_key,
        trading212_secret,
    ):
        """If min_conviction is outside [0, 100], ConfigManager exits with code 1.

        **Validates: Requirements 10.7**
        """
        _clear_config_env(monkeypatch)

        monkeypatch.setenv("OPENAI_API_KEY", openai_key)
        monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", alpha_vantage_key)
        monkeypatch.setenv("TRADING212_API_KEY", trading212_key)
        monkeypatch.setenv("TRADING212_API_SECRET", trading212_secret)
        monkeypatch.setenv("MIN_CONVICTION", str(min_conviction))

        with patch.object(ConfigManager, "_load_dotenv"):
            manager = ConfigManager()
            with pytest.raises(SystemExit) as exc_info:
                manager.load()
            assert exc_info.value.code == 1
