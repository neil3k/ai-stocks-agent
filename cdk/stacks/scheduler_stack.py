"""CDK stack defining EventBridge rules for scheduled tasks.

Creates rules for:
- scheduled-analysis: triggers on weekdays at 08:00, 12:00, 15:00 UTC (configurable)
- price-updater: triggers every 24 hours (configurable)

Schedule expressions are configurable via CDK context parameters, supporting
any valid cron expression for flexible scheduling.

Requirements: 15.7, 19.1, 19.6
"""

from aws_cdk import Duration, Stack
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from constructs import Construct


class SchedulerStack(Stack):
    """EventBridge rules for scheduled Agent tasks.

    Accepts compute_stack as a constructor parameter to target the
    scheduled-analysis and price-updater Lambda functions.

    Context Parameters (configurable via cdk.json or --context):
    - scheduled_analysis_cron_expressions: JSON list of cron expressions
      for analysis runs. Defaults to weekdays at 08:00, 12:00, 15:00 UTC.
    - price_updater_cron_expression: Single cron expression for price updates.
      Defaults to daily at 06:00 UTC.
    """

    # Default cron expressions for scheduled analysis (weekdays 08:00, 12:00, 15:00 UTC)
    DEFAULT_ANALYSIS_CRONS = [
        {"minute": "0", "hour": "8", "week_day": "MON-FRI"},
        {"minute": "0", "hour": "12", "week_day": "MON-FRI"},
        {"minute": "0", "hour": "15", "week_day": "MON-FRI"},
    ]

    # Default cron for price updater (every 24 hours, daily at 06:00 UTC)
    DEFAULT_PRICE_UPDATER_CRON = {"minute": "0", "hour": "6", "week_day": "*"}

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        compute_stack: Stack,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self._compute_stack = compute_stack

        # Load configurable cron expressions from CDK context (or use defaults)
        analysis_crons = self.node.try_get_context("scheduled_analysis_crons") or None
        price_updater_cron = (
            self.node.try_get_context("price_updater_cron") or None
        )

        # --- Scheduled Analysis Rules ---
        # Create one EventBridge rule per cron expression to support
        # multiple intraday triggers (weekdays 08:00, 12:00, 15:00 UTC by default)
        cron_configs = (
            analysis_crons if analysis_crons else self.DEFAULT_ANALYSIS_CRONS
        )

        self.analysis_rules: list[events.Rule] = []
        for idx, cron_config in enumerate(cron_configs):
            rule = events.Rule(
                self,
                f"ScheduledAnalysisRule{idx}",
                rule_name=f"AiStockTradingAgent-ScheduledAnalysis-{idx}",
                description=(
                    f"Triggers scheduled-analysis Lambda "
                    f"(cron config {idx}: {cron_config})"
                ),
                schedule=self._build_schedule(cron_config),
            )

            # Target the scheduled-analysis Lambda from compute_stack
            rule.add_target(
                targets.LambdaFunction(compute_stack.scheduled_analysis_fn)
            )

            self.analysis_rules.append(rule)

        # --- Price Updater Rule ---
        # Runs every 24 hours to update paper trade and portfolio prices
        # Uses rate(24 hours) expression as per requirements (Req 15.7)
        if price_updater_cron:
            price_schedule = self._build_schedule(price_updater_cron)
        else:
            price_schedule = events.Schedule.rate(Duration.hours(24))

        self.price_updater_rule = events.Rule(
            self,
            "PriceUpdaterRule",
            rule_name="AiStockTradingAgent-PriceUpdater",
            description="Triggers price-updater Lambda every 24 hours",
            schedule=price_schedule,
        )

        # Target the price-updater Lambda from compute_stack
        self.price_updater_rule.add_target(
            targets.LambdaFunction(compute_stack.price_updater_fn)
        )

    @staticmethod
    def _build_schedule(cron_config: dict) -> events.Schedule:
        """Build an EventBridge Schedule from a cron config dict.

        Handles the CDK constraint that 'day' and 'week_day' cannot both be
        specified. When 'week_day' is provided and is not '*', 'day' is omitted.
        When 'day' is provided and is not '*', 'week_day' is omitted.
        """
        kwargs: dict[str, str] = {
            "minute": cron_config.get("minute", "0"),
            "hour": cron_config.get("hour", "*"),
            "month": cron_config.get("month", "*"),
            "year": cron_config.get("year", "*"),
        }

        week_day = cron_config.get("week_day")
        day = cron_config.get("day")

        # CDK requires only one of 'day' or 'week_day', not both
        if week_day and week_day != "*":
            kwargs["week_day"] = week_day
        elif day and day != "*":
            kwargs["day"] = day
        else:
            # Neither specified or both are '*' — omit both (defaults to every day)
            pass

        return events.Schedule.cron(**kwargs)
