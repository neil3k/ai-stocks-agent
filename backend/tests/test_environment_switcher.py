"""Unit tests for EnvironmentSwitcher.

Tests environment switching between demo and live Trading 212 environments.
Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6
"""

import pytest

from src.services.environment_switcher import (
    DEMO_BASE_URL,
    LIVE_BASE_URL,
    EnvironmentSwitcher,
    TradingEnvironment,
)


class TestEnvironmentSwitcherDefaults:
    """Test that BrokerClient defaults to demo environment (Requirement 8.1)."""

    def test_defaults_to_demo(self):
        switcher = EnvironmentSwitcher()
        assert switcher.current_environment == TradingEnvironment.DEMO
        assert switcher.is_demo is True
        assert switcher.is_live is False

    def test_demo_base_url(self):
        switcher = EnvironmentSwitcher()
        assert switcher.base_url == DEMO_BASE_URL

    def test_explicit_demo_environment(self):
        switcher = EnvironmentSwitcher(current_environment="demo")
        assert switcher.current_environment == TradingEnvironment.DEMO

    def test_invalid_environment_defaults_to_demo(self):
        switcher = EnvironmentSwitcher(current_environment="invalid")
        assert switcher.current_environment == TradingEnvironment.DEMO

    def test_empty_environment_defaults_to_demo(self):
        switcher = EnvironmentSwitcher(current_environment="")
        assert switcher.current_environment == TradingEnvironment.DEMO


class TestExplicitConfirmation:
    """Test that live switching requires explicit user confirmation (Requirement 8.3)."""

    def test_request_switch_returns_confirmation_prompt(self):
        switcher = EnvironmentSwitcher()
        result = switcher.request_switch_to_live()

        assert result["requires_confirmation"] is True
        assert "WARNING" in result["message"]
        assert result["current_environment"] == "demo"
        assert result["target_environment"] == "live"

    def test_request_switch_when_already_live(self):
        switcher = EnvironmentSwitcher(current_environment="live")
        result = switcher.request_switch_to_live()

        assert result["requires_confirmation"] is False
        assert result["current_environment"] == "live"

    def test_confirm_switch_with_true_switches_to_live(self):
        switcher = EnvironmentSwitcher()
        result = switcher.confirm_switch_to_live(user_confirmed=True)

        assert result["switched"] is True
        assert result["environment"] == "live"
        assert result["base_url"] == LIVE_BASE_URL
        assert switcher.is_live is True

    def test_confirm_switch_with_false_stays_in_demo(self):
        switcher = EnvironmentSwitcher()
        result = switcher.confirm_switch_to_live(user_confirmed=False)

        assert result["switched"] is False
        assert result["environment"] == "demo"
        assert switcher.is_demo is True


class TestSameImplementation:
    """Test same implementation for both environments (Requirement 8.6)."""

    def test_demo_uses_demo_url(self):
        switcher = EnvironmentSwitcher(current_environment="demo")
        assert switcher.base_url == "https://demo.trading212.com/api/v0"

    def test_live_uses_live_url(self):
        switcher = EnvironmentSwitcher(current_environment="live")
        assert switcher.base_url == "https://live.trading212.com/api/v0"

    def test_switch_to_demo_always_works(self):
        switcher = EnvironmentSwitcher(current_environment="live")
        result = switcher.switch_to_demo()

        assert result["switched"] is True
        assert result["environment"] == "demo"
        assert switcher.is_demo is True

    def test_get_environment_config(self):
        switcher = EnvironmentSwitcher()
        config = switcher.get_environment_config()

        assert config["environment"] == "demo"
        assert config["base_url"] == DEMO_BASE_URL
        assert config["is_live"] is False
        assert config["is_demo"] is True
        assert config["switch_confirmed"] is False

    def test_config_after_switch_to_live(self):
        switcher = EnvironmentSwitcher()
        switcher.confirm_switch_to_live(user_confirmed=True)
        config = switcher.get_environment_config()

        assert config["environment"] == "live"
        assert config["base_url"] == LIVE_BASE_URL
        assert config["is_live"] is True
        assert config["is_demo"] is False
        assert config["switch_confirmed"] is True
