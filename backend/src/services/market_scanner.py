"""Market Scanner service for automatic discovery of investment opportunities.

Orchestrates the scan cycle: builds universe, applies screening filters,
manages watchlist additions/removals, and optionally generates AI rationale
for each passing ticker.
"""

import logging
import time
from typing import Optional

from src.models.scanner import ScanSummary, ScreeningResult
from src.services.discovery_history_service import DiscoveryHistoryService
from src.services.rationale_generator import (
    BEDROCK_TIMEOUT_SECONDS,
    RationaleGenerator,
    ScreeningContext,
)

logger = logging.getLogger(__name__)


class MarketScanner:
    """Orchestrates the market scanning cycle.

    Builds the market universe, screens instruments against configurable
    criteria, auto-adds passing tickers to the watchlist (with optional
    AI rationale), and evaluates auto-removals.

    Args:
        universe_builder: Builds the filtered market universe.
        screening_filter: Applies screening criteria to candidates.
        watchlist_manager: Manages watchlist state and mutations.
        config_loader: Loads and validates scanner configuration.
        history_service: Persists discovery history records.
        rationale_generator: Optional AI rationale generator. When None,
            rationale generation is disabled (feature toggle).
        scan_budget_seconds: Maximum time budget for the scan cycle
            (default: 300 seconds / 5 minutes).
    """

    def __init__(
        self,
        universe_builder,
        screening_filter,
        watchlist_manager,
        config_loader,
        history_service: DiscoveryHistoryService,
        rationale_generator: Optional[RationaleGenerator] = None,
        scan_budget_seconds: int = 300,
    ):
        self._universe_builder = universe_builder
        self._screening_filter = screening_filter
        self._watchlist_manager = watchlist_manager
        self._config_loader = config_loader
        self._history_service = history_service
        self._rationale_generator = rationale_generator
        self._scan_budget_seconds = scan_budget_seconds

    def run_scan(self, user_id: str) -> ScanSummary:
        """Execute a full scan cycle.

        1. Load config and cursor
        2. Build filtered universe
        3. Screen instruments (up to request limit)
        4. Auto-add passing instruments to watchlist (with AI rationale)
        5. Evaluate auto-removals
        6. Persist scan summary and cursor

        For each passing ticker, if a RationaleGenerator is configured and
        the scan budget has not been exhausted, generates an AI rationale
        before adding the ticker to the watchlist. If the budget is nearly
        exhausted (remaining < BEDROCK_TIMEOUT_SECONDS + 1), rationale
        generation is skipped and None is stored.

        Args:
            user_id: Owner user ID.

        Returns:
            ScanSummary with counts and status.
        """
        import uuid
        from datetime import datetime, timezone

        scan_start = time.time()
        errors: list[dict] = []

        # Load scanner configuration
        config = self._config_loader.load(user_id)

        # Load cursor for resumption
        cursor = self._config_loader.load_cursor(user_id)

        # Build the filtered universe
        try:
            portfolio_tickers = self._get_portfolio_tickers(user_id)
            pending_tickers = self._get_pending_tickers(user_id)
            blocked_tickers = self._config_loader.load_blocked_tickers(user_id)

            universe = self._universe_builder.build_universe(
                portfolio_tickers=portfolio_tickers,
                pending_tickers=pending_tickers,
                blocked_tickers=blocked_tickers,
            )
        except Exception as e:
            logger.error("Failed to build universe: %s", str(e))
            errors.append({"phase": "universe_build", "error": str(e)})
            universe = []

        # Screen instruments
        screening_result = ScreeningResult(
            passing_tickers=[],
            screened_count=0,
            excluded_count=0,
            new_cursor=cursor,
            completed=False,
        )

        if universe:
            try:
                screening_result = self._screening_filter.screen(
                    tickers=universe,
                    cursor=cursor,
                    max_requests=config.max_requests_per_cycle,
                )
            except Exception as e:
                logger.error("Screening failed: %s", str(e))
                errors.append({"phase": "screening", "error": str(e)})

        # Auto-add passing tickers to watchlist with AI rationale
        tickers_added = 0
        for ticker in screening_result.passing_tickers:
            elapsed = time.time() - scan_start
            budget_remaining = self._scan_budget_seconds - elapsed

            # Generate rationale if budget allows and generator is available
            ai_rationale: Optional[str] = None
            if (
                self._rationale_generator is not None
                and budget_remaining > BEDROCK_TIMEOUT_SECONDS + 1
            ):
                context = self._build_screening_context(
                    ticker, screening_result, config
                )
                ai_rationale = self._rationale_generator.generate_rationale(
                    context
                )
            elif self._rationale_generator is not None:
                logger.info(
                    "Skipping rationale for %s — scan budget nearly exhausted "
                    "(%.1fs remaining)",
                    ticker,
                    budget_remaining,
                )

            # Record addition (proceeds regardless of rationale result)
            try:
                criteria_met = self._get_criteria_met(ticker, config)
                conviction_score = self._calculate_conviction_score(
                    ticker, config
                )

                self._history_service.record_addition(
                    ticker=ticker,
                    conviction_score=conviction_score,
                    criteria_met=criteria_met,
                    user_id=user_id,
                    ai_rationale=ai_rationale,
                )
                tickers_added += 1
            except Exception as e:
                logger.error(
                    "Failed to record addition for %s: %s", ticker, str(e)
                )
                errors.append(
                    {"phase": "addition", "ticker": ticker, "error": str(e)}
                )

        # Evaluate auto-removals
        tickers_removed = 0
        try:
            removed = self._watchlist_manager.evaluate_removals(
                watchlist=self._get_watchlist(user_id),
                score_history=self._get_score_history(user_id),
            )
            tickers_removed = len(removed)
        except Exception as e:
            logger.error("Auto-removal evaluation failed: %s", str(e))
            errors.append({"phase": "removals", "error": str(e)})

        # Save cursor position
        try:
            self._config_loader.save_cursor(
                user_id, screening_result.new_cursor
            )
        except Exception as e:
            logger.error("Failed to save cursor: %s", str(e))
            errors.append({"phase": "cursor_save", "error": str(e)})

        # Build and persist scan summary
        now = datetime.now(timezone.utc)
        scan_id = f"{int(now.timestamp() * 1000):013d}-{uuid.uuid4().hex[:12]}"

        summary = ScanSummary(
            scan_id=scan_id,
            user_id=user_id,
            timestamp=now,
            universe_size=len(universe),
            screened_count=screening_result.screened_count,
            passing_count=len(screening_result.passing_tickers),
            tickers_added=tickers_added,
            tickers_removed=tickers_removed,
            cursor_position=screening_result.new_cursor,
            completed_full_universe=screening_result.completed,
            errors=errors,
        )

        try:
            self._history_service.record_scan_summary(summary, user_id)
        except Exception as e:
            logger.error("Failed to persist scan summary: %s", str(e))

        return summary

    def _build_screening_context(
        self, ticker: str, screening_result: ScreeningResult, config
    ) -> ScreeningContext:
        """Build a ScreeningContext for rationale generation.

        Constructs the context from the screening data available for
        the given ticker, including criteria met and measured values.

        Args:
            ticker: The ticker symbol that passed screening.
            screening_result: The screening result containing pass data.
            config: The scanner configuration.

        Returns:
            ScreeningContext populated with available screening data.
        """
        criteria_met = self._get_criteria_met(ticker, config)
        screening_data = self._get_screening_data(ticker)

        return ScreeningContext(
            ticker=ticker,
            criteria_met=criteria_met,
            market_cap=screening_data.get("market_cap"),
            market_cap_currency=screening_data.get("market_cap_currency"),
            avg_daily_volume=screening_data.get("avg_daily_volume"),
            price_change_pct=screening_data.get("price_change_pct"),
            price_period_days=config.price_period_days,
            sector=screening_data.get("sector"),
        )

    def _get_criteria_met(self, ticker: str, config) -> list[str]:
        """Get the list of criteria names that a ticker satisfied.

        Args:
            ticker: The ticker symbol.
            config: The scanner configuration.

        Returns:
            List of criterion name strings.
        """
        # Delegate to screening filter for criteria details
        return self._screening_filter.get_criteria_met(ticker)

    def _get_screening_data(self, ticker: str) -> dict:
        """Get the raw screening data for a ticker.

        Args:
            ticker: The ticker symbol.

        Returns:
            Dict with screening metrics (market_cap, avg_daily_volume, etc.)
        """
        return self._screening_filter.get_screening_data(ticker)

    def _calculate_conviction_score(self, ticker: str, config) -> int:
        """Calculate conviction score for a passing ticker.

        Args:
            ticker: The ticker symbol.
            config: The scanner configuration.

        Returns:
            Integer conviction score.
        """
        return self._screening_filter.get_conviction_score(ticker)

    def _get_portfolio_tickers(self, user_id: str) -> set[str]:
        """Get tickers currently held in the portfolio.

        Args:
            user_id: Owner user ID.

        Returns:
            Set of portfolio ticker symbols.
        """
        # Placeholder — depends on portfolio service integration
        return set()

    def _get_pending_tickers(self, user_id: str) -> set[str]:
        """Get tickers with pending recommendations.

        Args:
            user_id: Owner user ID.

        Returns:
            Set of pending ticker symbols.
        """
        # Placeholder — depends on recommendations service integration
        return set()

    def _get_watchlist(self, user_id: str) -> list:
        """Get the current watchlist entries.

        Args:
            user_id: Owner user ID.

        Returns:
            List of WatchlistEntry objects.
        """
        return self._watchlist_manager.get_watchlist(user_id)

    def _get_score_history(self, user_id: str) -> dict:
        """Get conviction score history for watchlist tickers.

        Args:
            user_id: Owner user ID.

        Returns:
            Dict mapping ticker -> list of recent scores.
        """
        return self._watchlist_manager.get_score_history(user_id)
