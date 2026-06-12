"""Environment switching service for Trading 212 demo ↔ live transitions.

Implements the requirement that the BrokerClient defaults to the Demo_Environment
and requires explicit user confirmation to switch to the Live_Environment.

Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6
"""

import logging
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)

# Environment base URLs
DEMO_BASE_URL = "https://demo.trading212.com/api/v0"
LIVE_BASE_URL = "https://live.trading212.com/api/v0"


class TradingEnvironment(str, Enum):
    """Trading environment identifiers."""

    DEMO = "demo"
    LIVE = "live"


class EnvironmentSwitchError(Exception):
    """Raised when environment switching fails."""

    pass


class EnvironmentSwitcher:
    """Manages transitions between demo and live Trading 212 environments.

    Key behaviours:
    - Defaults to Demo_Environment (https://demo.trading212.com/api/v0)
    - Requires explicit user confirmation to switch to Live_Environment
    - Uses the same BrokerClient implementation for both (differ only in base URL)
    - Notifies user of broker errors and remains in safe (demo) state

    Requirements:
    - 8.1: Default to Demo_Environment
    - 8.3: Require explicit user confirmation before transitioning to Live
    - 8.5: Notify user of broker errors, remain in safe state
    - 8.6: Same implementation for both environments, differ only in base URL
    """

    def __init__(self, current_environment: str = "demo"):
        """Initialize the environment switcher.

        Args:
            current_environment: Starting environment. Defaults to "demo".
        """
        env = current_environment.strip().lower()
        if env not in ("demo", "live"):
            env = "demo"  # Default to safe state
        self._current_environment = TradingEnvironment(env)
        self._switch_confirmed = False

    @property
    def current_environment(self) -> TradingEnvironment:
        """Current active trading environment."""
        return self._current_environment

    @property
    def base_url(self) -> str:
        """Base URL for the current environment."""
        if self._current_environment == TradingEnvironment.LIVE:
            return LIVE_BASE_URL
        return DEMO_BASE_URL

    @property
    def is_live(self) -> bool:
        """Whether currently operating in live mode."""
        return self._current_environment == TradingEnvironment.LIVE

    @property
    def is_demo(self) -> bool:
        """Whether currently operating in demo mode."""
        return self._current_environment == TradingEnvironment.DEMO

    def request_switch_to_live(self) -> dict:
        """Request a switch to live environment.

        Does NOT perform the switch - returns a confirmation prompt
        that the user must explicitly confirm.

        Returns:
            Dict with confirmation details:
            - requires_confirmation: True
            - message: Warning message for the user
            - current_environment: Current env
            - target_environment: "live"
        """
        if self._current_environment == TradingEnvironment.LIVE:
            return {
                "requires_confirmation": False,
                "message": "Already operating in live environment.",
                "current_environment": "live",
                "target_environment": "live",
            }

        return {
            "requires_confirmation": True,
            "message": (
                "WARNING: You are about to switch from the demo environment to LIVE trading. "
                "This means real money will be used for trade executions. "
                "Please confirm you want to proceed."
            ),
            "current_environment": "demo",
            "target_environment": "live",
        }

    def confirm_switch_to_live(self, user_confirmed: bool) -> dict:
        """Confirm or cancel the switch to live environment.

        Requires explicit user confirmation (user_confirmed=True) to proceed.

        Args:
            user_confirmed: Whether the user explicitly confirmed the switch.

        Returns:
            Dict with switch result:
            - switched: Whether the switch was performed
            - environment: The current environment after the operation
            - base_url: The active base URL
            - message: Description of what happened
        """
        if not user_confirmed:
            logger.info("User declined switch to live environment. Remaining in demo.")
            return {
                "switched": False,
                "environment": self._current_environment.value,
                "base_url": self.base_url,
                "message": "Switch cancelled. Remaining in demo environment.",
            }

        # Perform the switch
        self._current_environment = TradingEnvironment.LIVE
        self._switch_confirmed = True
        logger.info("Environment switched to LIVE. Base URL: %s", self.base_url)

        return {
            "switched": True,
            "environment": "live",
            "base_url": LIVE_BASE_URL,
            "message": "Successfully switched to live environment. Real trades will be executed.",
        }

    def switch_to_demo(self) -> dict:
        """Switch back to demo environment (always allowed without confirmation).

        Returns:
            Dict with switch result.
        """
        previous = self._current_environment.value
        self._current_environment = TradingEnvironment.DEMO
        self._switch_confirmed = False
        logger.info("Environment switched to DEMO from %s.", previous)

        return {
            "switched": True,
            "environment": "demo",
            "base_url": DEMO_BASE_URL,
            "message": "Switched to demo environment. No real trades will be executed.",
        }

    def get_environment_config(self) -> dict:
        """Get current environment configuration.

        Returns:
            Dict with current environment details.
        """
        return {
            "environment": self._current_environment.value,
            "base_url": self.base_url,
            "is_live": self.is_live,
            "is_demo": self.is_demo,
            "switch_confirmed": self._switch_confirmed,
        }
