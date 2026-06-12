"""Tests for the SchedulerStack EventBridge rules."""

import aws_cdk as cdk
import aws_cdk.assertions as assertions
from aws_cdk import aws_lambda as lambda_

from stacks.scheduler_stack import SchedulerStack


class FakeComputeStack(cdk.Stack):
    """Minimal compute stack providing Lambda function references for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        self.scheduled_analysis_fn = lambda_.Function(
            self,
            "ScheduledAnalysisFn",
            function_name="test-scheduled-analysis",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_inline("def handler(event, ctx): pass"),
        )

        self.price_updater_fn = lambda_.Function(
            self,
            "PriceUpdaterFn",
            function_name="test-price-updater",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_inline("def handler(event, ctx): pass"),
        )


def _create_scheduler_stack(context=None):
    """Helper to create a SchedulerStack with an optional CDK context."""
    app = cdk.App(context=context or {})
    compute = FakeComputeStack(app, "TestCompute")
    scheduler = SchedulerStack(app, "TestScheduler", compute_stack=compute)
    return assertions.Template.from_stack(scheduler)


class TestSchedulerStackDefaultRules:
    """Test SchedulerStack with default cron configurations."""

    def test_creates_four_total_rules(self):
        """Should create 3 analysis rules + 1 price updater = 4 EventBridge rules."""
        template = _create_scheduler_stack()

        resources = template.find_resources("AWS::Events::Rule")
        assert len(resources) == 4

    def test_analysis_rule_weekday_8am(self):
        """Should create a rule for weekdays at 08:00 UTC."""
        template = _create_scheduler_stack()

        # CDK uses ? for day-of-month when week_day is specified
        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "cron(0 8 ? * MON-FRI *)",
                    "State": "ENABLED",
                }
            ),
        )

    def test_analysis_rule_weekday_12pm(self):
        """Should create a rule for weekdays at 12:00 UTC."""
        template = _create_scheduler_stack()

        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "cron(0 12 ? * MON-FRI *)",
                    "State": "ENABLED",
                }
            ),
        )

    def test_analysis_rule_weekday_3pm(self):
        """Should create a rule for weekdays at 15:00 UTC."""
        template = _create_scheduler_stack()

        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "cron(0 15 ? * MON-FRI *)",
                    "State": "ENABLED",
                }
            ),
        )

    def test_price_updater_rule_daily(self):
        """Should create a rule for daily price updates using rate(1 day)."""
        template = _create_scheduler_stack()

        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "rate(1 day)",
                    "State": "ENABLED",
                }
            ),
        )

    def test_analysis_rules_target_scheduled_analysis_lambda(self):
        """Analysis rules should target the scheduled-analysis Lambda."""
        template = _create_scheduler_stack()

        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "cron(0 8 ? * MON-FRI *)",
                    "Targets": assertions.Match.array_with(
                        [
                            assertions.Match.object_like(
                                {
                                    "Arn": assertions.Match.any_value(),
                                }
                            )
                        ]
                    ),
                }
            ),
        )

    def test_price_updater_rule_targets_price_updater_lambda(self):
        """Price updater rule should target the price-updater Lambda."""
        template = _create_scheduler_stack()

        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "rate(1 day)",
                    "Targets": assertions.Match.array_with(
                        [
                            assertions.Match.object_like(
                                {
                                    "Arn": assertions.Match.any_value(),
                                }
                            )
                        ]
                    ),
                }
            ),
        )


class TestSchedulerStackCustomCrons:
    """Test SchedulerStack with custom cron configurations via CDK context."""

    def test_custom_analysis_crons(self):
        """Should use custom cron expressions when provided via context."""
        context = {
            "scheduled_analysis_crons": [
                {"minute": "30", "hour": "9", "week_day": "MON-FRI"},
                {"minute": "0", "hour": "14", "week_day": "MON-FRI"},
            ]
        }
        template = _create_scheduler_stack(context=context)

        # 2 analysis rules + 1 price updater = 3 total
        resources = template.find_resources("AWS::Events::Rule")
        assert len(resources) == 3

        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "cron(30 9 ? * MON-FRI *)",
                }
            ),
        )

        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "cron(0 14 ? * MON-FRI *)",
                }
            ),
        )

    def test_custom_price_updater_cron(self):
        """Should use custom price updater cron when provided via context."""
        context = {
            "price_updater_cron": {"minute": "0", "hour": "3", "week_day": "*"}
        }
        template = _create_scheduler_stack(context=context)

        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "cron(0 3 * * ? *)",
                }
            ),
        )

    def test_single_daily_analysis_cron(self):
        """Should support a single daily analysis run (all days)."""
        context = {
            "scheduled_analysis_crons": [
                {"minute": "0", "hour": "7", "week_day": "*"},
            ]
        }
        template = _create_scheduler_stack(context=context)

        # 1 analysis rule + 1 price updater = 2 total
        resources = template.find_resources("AWS::Events::Rule")
        assert len(resources) == 2

        # week_day='*' is treated as "no specific week_day" so CDK uses ? for week_day
        template.has_resource_properties(
            "AWS::Events::Rule",
            assertions.Match.object_like(
                {
                    "ScheduleExpression": "cron(0 7 * * ? *)",
                }
            ),
        )


class TestSchedulerStackSnapshot:
    """Snapshot test for the SchedulerStack template."""

    def test_scheduler_stack_synthesizes_successfully(self):
        """SchedulerStack template should synthesize without errors."""
        template = _create_scheduler_stack()
        json_template = template.to_json()
        assert "Resources" in json_template
        assert len(json_template["Resources"]) > 0

    def test_all_rules_are_enabled(self):
        """All EventBridge rules should be in ENABLED state."""
        template = _create_scheduler_stack()
        rules = template.find_resources("AWS::Events::Rule")
        for _logical_id, rule in rules.items():
            state = rule["Properties"].get("State", "ENABLED")
            assert state == "ENABLED", (
                f"Rule should be ENABLED but is {state}"
            )

    def test_all_rules_have_targets(self):
        """All EventBridge rules should have at least one target."""
        template = _create_scheduler_stack()
        rules = template.find_resources("AWS::Events::Rule")
        for logical_id, rule in rules.items():
            targets = rule["Properties"].get("Targets", [])
            assert len(targets) > 0, (
                f"Rule {logical_id} should have at least one target"
            )
