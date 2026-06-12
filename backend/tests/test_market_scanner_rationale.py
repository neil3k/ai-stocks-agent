"""Unit tests for MarketScanner rationale integration.

Tests that:
- Scan cycle calls generate_rationale for each passing ticker when budget allows
- Scan cycle skips rationale when budget nearly exhausted
- Scan cycle proceeds normally when rationale_generator is None (feature toggle)

Requirements: 1.1, 6.1, 6.2, 6.3
"""

from unittest.mock import MagicMock, patch

import pytest

from src.models.scanner import ScreeningResult
from src.services.market_scanner import MarketScanner
from src.services.rationale_generator import BEDROCK_TIMEOUT_SECONDS


@pytest.fixture
def mock_universe_builder():
    """Create a mock universe builder."""
    builder = MagicMock()
    builder.build_universe.return_value = ["AAPL", "MSFT", "GOOG"]
    return builder


@pytest.fixture
def mock_screening_filter():
    """Create a mock screening filter that passes all tickers."""
    sf = MagicMock()
    sf.screen.return_value = ScreeningResult(
        passing_tickers=["AAPL", "MSFT", "GOOG"],
        screened_count=3,
        excluded_count=0,
        new_cursor=3,
        completed=True,
    )
    sf.get_criteria_met.return_value = ["market_cap", "volume"]
    sf.get_screening_data.return_value = {
        "market_cap": 1_000_000_000_000.0,
        "market_cap_currency": "USD",
        "avg_daily_volume": 10_000_000.0,
        "price_change_pct": 5.5,
        "sector": "Technology",
    }
    sf.get_conviction_score.return_value = 75
    return sf


@pytest.fixture
def mock_watchlist_manager():
    """Create a mock watchlist manager."""
    wm = MagicMock()
    wm.evaluate_removals.return_value = []
    wm.get_watchlist.return_value = []
    wm.get_score_history.return_value = {}
    return wm


@pytest.fixture
def mock_config_loader():
    """Create a mock config loader."""
    cl = MagicMock()
    config = MagicMock()
    config.max_requests_per_cycle = 300
    config.price_period_days = 10
    cl.load.return_value = config
    cl.load_cursor.return_value = 0
    cl.load_blocked_tickers.return_value = set()
    return cl


@pytest.fixture
def mock_history_service():
    """Create a mock discovery history service."""
    return MagicMock()


@pytest.fixture
def mock_rationale_generator():
    """Create a mock rationale generator that returns rationale text."""
    rg = MagicMock()
    rg.generate_rationale.return_value = (
        "This ticker passed screening due to strong market capitalisation. "
        "Volume and price momentum also met thresholds."
    )
    return rg


class TestScanCycleCallsGenerateRationale:
    """Test that scan cycle calls generate_rationale for each passing ticker when budget allows."""

    @patch("src.services.market_scanner.time.time")
    def test_calls_generate_rationale_for_each_passing_ticker(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
        mock_rationale_generator,
    ):
        """When budget allows, generate_rationale is called once per passing ticker."""
        # Time stays well within budget (scan_start=0, elapsed=1s each call)
        mock_time.side_effect = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=mock_rationale_generator,
            scan_budget_seconds=300,
        )

        scanner.run_scan("user-123")

        # generate_rationale should be called once for each of the 3 passing tickers
        assert mock_rationale_generator.generate_rationale.call_count == 3

    @patch("src.services.market_scanner.time.time")
    def test_passes_screening_context_to_generate_rationale(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
        mock_rationale_generator,
    ):
        """The screening context passed to generate_rationale contains the correct ticker."""
        # Only one passing ticker for simpler assertion
        mock_screening_filter.screen.return_value = ScreeningResult(
            passing_tickers=["AAPL"],
            screened_count=1,
            excluded_count=0,
            new_cursor=1,
            completed=True,
        )
        mock_time.side_effect = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=mock_rationale_generator,
            scan_budget_seconds=300,
        )

        scanner.run_scan("user-123")

        # Verify the context passed to generate_rationale has the right ticker
        call_args = mock_rationale_generator.generate_rationale.call_args
        context = call_args[0][0]
        assert context.ticker == "AAPL"

    @patch("src.services.market_scanner.time.time")
    def test_rationale_passed_to_record_addition(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
        mock_rationale_generator,
    ):
        """The rationale text from generate_rationale is passed to record_addition."""
        mock_screening_filter.screen.return_value = ScreeningResult(
            passing_tickers=["AAPL"],
            screened_count=1,
            excluded_count=0,
            new_cursor=1,
            completed=True,
        )
        mock_time.side_effect = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]

        rationale_text = "Strong market cap. Good volume metrics."
        mock_rationale_generator.generate_rationale.return_value = rationale_text

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=mock_rationale_generator,
            scan_budget_seconds=300,
        )

        scanner.run_scan("user-123")

        # Verify record_addition was called with the rationale
        mock_history_service.record_addition.assert_called_once()
        call_kwargs = mock_history_service.record_addition.call_args[1]
        assert call_kwargs["ai_rationale"] == rationale_text


class TestScanCycleSkipsRationaleOnBudgetExhaustion:
    """Test that scan cycle skips rationale when budget nearly exhausted."""

    @patch("src.services.market_scanner.time.time")
    def test_skips_rationale_when_budget_nearly_exhausted(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
        mock_rationale_generator,
    ):
        """When remaining budget <= BEDROCK_TIMEOUT_SECONDS + 1, rationale is skipped."""
        budget = 10  # 10 seconds total budget
        # scan_start=0, then elapsed checks show budget nearly exhausted
        # Budget remaining must be <= BEDROCK_TIMEOUT_SECONDS + 1 = 4
        # So elapsed must be >= budget - 4 = 6
        mock_time.side_effect = [0.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=mock_rationale_generator,
            scan_budget_seconds=budget,
        )

        scanner.run_scan("user-123")

        # generate_rationale should NOT be called for any ticker
        mock_rationale_generator.generate_rationale.assert_not_called()

    @patch("src.services.market_scanner.time.time")
    def test_stores_none_rationale_when_budget_exhausted(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
        mock_rationale_generator,
    ):
        """When budget is exhausted, record_addition is called with ai_rationale=None."""
        mock_screening_filter.screen.return_value = ScreeningResult(
            passing_tickers=["AAPL"],
            screened_count=1,
            excluded_count=0,
            new_cursor=1,
            completed=True,
        )
        budget = 10
        # Elapsed = 7s, remaining = 3s which is <= BEDROCK_TIMEOUT_SECONDS + 1 = 4
        mock_time.side_effect = [0.0, 7.0, 8.0, 9.0, 10.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=mock_rationale_generator,
            scan_budget_seconds=budget,
        )

        scanner.run_scan("user-123")

        # record_addition should be called with ai_rationale=None
        mock_history_service.record_addition.assert_called_once()
        call_kwargs = mock_history_service.record_addition.call_args[1]
        assert call_kwargs["ai_rationale"] is None

    @patch("src.services.market_scanner.time.time")
    def test_partial_budget_exhaustion_some_tickers_get_rationale(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
        mock_rationale_generator,
    ):
        """First tickers get rationale, later tickers are skipped when budget runs out."""
        budget = 10
        # scan_start=0
        # First ticker: elapsed=1s, remaining=9s > 4 → generates rationale
        # Second ticker: elapsed=5s, remaining=5s > 4 → generates rationale
        # Third ticker: elapsed=7s, remaining=3s <= 4 → skips rationale
        mock_time.side_effect = [0.0, 1.0, 5.0, 7.0, 8.0, 9.0, 10.0, 11.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=mock_rationale_generator,
            scan_budget_seconds=budget,
        )

        scanner.run_scan("user-123")

        # generate_rationale called for first 2 tickers, not the third
        assert mock_rationale_generator.generate_rationale.call_count == 2

        # record_addition called 3 times (all tickers still added)
        assert mock_history_service.record_addition.call_count == 3

        # Third call should have ai_rationale=None
        third_call_kwargs = mock_history_service.record_addition.call_args_list[2][1]
        assert third_call_kwargs["ai_rationale"] is None

    @patch("src.services.market_scanner.time.time")
    def test_ticker_still_added_when_rationale_skipped(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
        mock_rationale_generator,
    ):
        """Even when rationale is skipped due to budget, the ticker is still added."""
        budget = 5
        # Elapsed is always beyond budget threshold
        mock_time.side_effect = [0.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=mock_rationale_generator,
            scan_budget_seconds=budget,
        )

        summary = scanner.run_scan("user-123")

        # All 3 tickers should still be added
        assert summary.tickers_added == 3
        assert mock_history_service.record_addition.call_count == 3


class TestScanCycleWithoutRationaleGenerator:
    """Test scan cycle proceeds normally when rationale_generator is None (feature toggle)."""

    @patch("src.services.market_scanner.time.time")
    def test_scan_completes_when_rationale_generator_is_none(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
    ):
        """Scan cycle completes successfully when rationale_generator is not provided."""
        mock_time.side_effect = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=None,  # Feature toggle: disabled
            scan_budget_seconds=300,
        )

        summary = scanner.run_scan("user-123")

        # Scan should complete successfully
        assert summary.tickers_added == 3
        assert summary.passing_count == 3

    @patch("src.services.market_scanner.time.time")
    def test_record_addition_called_with_none_rationale_when_generator_disabled(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
    ):
        """When rationale_generator is None, record_addition is called with ai_rationale=None."""
        mock_screening_filter.screen.return_value = ScreeningResult(
            passing_tickers=["AAPL"],
            screened_count=1,
            excluded_count=0,
            new_cursor=1,
            completed=True,
        )
        mock_time.side_effect = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=None,
            scan_budget_seconds=300,
        )

        scanner.run_scan("user-123")

        mock_history_service.record_addition.assert_called_once()
        call_kwargs = mock_history_service.record_addition.call_args[1]
        assert call_kwargs["ai_rationale"] is None

    @patch("src.services.market_scanner.time.time")
    def test_no_rationale_calls_when_generator_is_none(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
    ):
        """When rationale_generator is None, no rationale-related calls are attempted."""
        mock_time.side_effect = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=None,
            scan_budget_seconds=300,
        )

        summary = scanner.run_scan("user-123")

        # All tickers are still added to the watchlist
        assert mock_history_service.record_addition.call_count == 3
        assert summary.errors == []

    @patch("src.services.market_scanner.time.time")
    def test_scan_summary_correct_when_generator_disabled(
        self,
        mock_time,
        mock_universe_builder,
        mock_screening_filter,
        mock_watchlist_manager,
        mock_config_loader,
        mock_history_service,
    ):
        """Scan summary has correct counts even without rationale generator."""
        mock_time.side_effect = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]

        scanner = MarketScanner(
            universe_builder=mock_universe_builder,
            screening_filter=mock_screening_filter,
            watchlist_manager=mock_watchlist_manager,
            config_loader=mock_config_loader,
            history_service=mock_history_service,
            rationale_generator=None,
            scan_budget_seconds=300,
        )

        summary = scanner.run_scan("user-123")

        assert summary.universe_size == 3
        assert summary.screened_count == 3
        assert summary.passing_count == 3
        assert summary.tickers_added == 3
        assert summary.tickers_removed == 0
