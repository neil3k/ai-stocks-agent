"""Tests for the MonitoringStack (CloudWatch log groups and alarms)."""

import aws_cdk as cdk
import aws_cdk.assertions as assertions
from aws_cdk import aws_lambda as lambda_

from stacks.monitoring_stack import MonitoringStack


class FakeComputeStack(cdk.Stack):
    """Minimal compute stack for testing."""

    def __init__(self, scope, construct_id, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        self.scheduled_analysis_fn = lambda_.Function(
            self,
            "ScheduledAnalysisFn",
            function_name="test-scheduled-analysis",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=lambda_.Code.from_inline("def handler(e, c): pass"),
        )


def _create_monitoring_template(context=None) -> assertions.Template:
    """Helper to create a MonitoringStack template for testing."""
    app = cdk.App(context=context or {})
    compute = FakeComputeStack(app, "TestCompute")
    stack = MonitoringStack(app, "TestMonitoring", compute_stack=compute)
    return assertions.Template.from_stack(stack)


class TestCloudWatchLogGroups:
    """Assert CloudWatch log groups are created."""

    def test_creates_log_groups_for_all_lambda_functions(self):
        """Should create 9 log groups (one per Lambda function)."""
        template = _create_monitoring_template()
        template.resource_count_is("AWS::Logs::LogGroup", 9)

    def test_log_groups_have_30_day_retention(self):
        """All log groups should have 30-day (ONE_MONTH) retention."""
        template = _create_monitoring_template()
        log_groups = template.find_resources("AWS::Logs::LogGroup")
        for _logical_id, lg in log_groups.items():
            retention = lg["Properties"].get("RetentionInDays")
            assert retention == 30, (
                f"Log group should have 30-day retention, got {retention}"
            )

    def test_log_group_name_pattern(self):
        """Log groups should follow /aws/lambda/ai-stock-agent-* naming."""
        template = _create_monitoring_template()
        log_groups = template.find_resources("AWS::Logs::LogGroup")
        for _logical_id, lg in log_groups.items():
            name = lg["Properties"].get("LogGroupName", "")
            assert name.startswith("/aws/lambda/ai-stock-agent-"), (
                f"Log group name should start with '/aws/lambda/ai-stock-agent-', got '{name}'"
            )


class TestCloudWatchAlarms:
    """Assert CloudWatch alarms are configured."""

    def test_creates_scheduled_analysis_alarm(self):
        """Should create an alarm for scheduled-analysis failures."""
        template = _create_monitoring_template()
        template.resource_count_is("AWS::CloudWatch::Alarm", 1)

    def test_alarm_monitors_lambda_errors(self):
        """Alarm should monitor the AWS/Lambda Errors metric."""
        template = _create_monitoring_template()
        template.has_resource_properties(
            "AWS::CloudWatch::Alarm",
            assertions.Match.object_like(
                {
                    "Namespace": "AWS/Lambda",
                    "MetricName": "Errors",
                }
            ),
        )

    def test_alarm_threshold_is_one(self):
        """Alarm should trigger on >= 1 error (> 0 for 1 evaluation period)."""
        template = _create_monitoring_template()
        template.has_resource_properties(
            "AWS::CloudWatch::Alarm",
            assertions.Match.object_like(
                {
                    "Threshold": 1,
                    "ComparisonOperator": "GreaterThanOrEqualToThreshold",
                }
            ),
        )

    def test_alarm_evaluation_period(self):
        """Alarm should evaluate over 1 evaluation period."""
        template = _create_monitoring_template()
        template.has_resource_properties(
            "AWS::CloudWatch::Alarm",
            assertions.Match.object_like(
                {
                    "EvaluationPeriods": 1,
                    "Period": 300,
                }
            ),
        )

    def test_alarm_treats_missing_data_as_not_breaching(self):
        """Alarm should treat missing data as not breaching."""
        template = _create_monitoring_template()
        template.has_resource_properties(
            "AWS::CloudWatch::Alarm",
            assertions.Match.object_like(
                {
                    "TreatMissingData": "notBreaching",
                }
            ),
        )

    def test_alarm_has_sns_action(self):
        """Alarm should send notifications to the SNS topic."""
        template = _create_monitoring_template()
        template.has_resource_properties(
            "AWS::CloudWatch::Alarm",
            assertions.Match.object_like(
                {
                    "AlarmActions": assertions.Match.any_value(),
                }
            ),
        )


class TestSNSTopic:
    """Assert SNS topic for alarm notifications."""

    def test_creates_sns_topic(self):
        """Should create an SNS topic for alarm notifications."""
        template = _create_monitoring_template()
        template.resource_count_is("AWS::SNS::Topic", 1)

    def test_sns_topic_name(self):
        """SNS topic should be named correctly."""
        template = _create_monitoring_template()
        template.has_resource_properties(
            "AWS::SNS::Topic",
            assertions.Match.object_like(
                {
                    "TopicName": "ai-stock-agent-alarm-notifications",
                }
            ),
        )

    def test_email_subscription_when_configured(self):
        """Should create email subscription when alarm_email context is provided."""
        template = _create_monitoring_template(
            context={"alarm_email": "test@example.com"}
        )
        template.has_resource_properties(
            "AWS::SNS::Subscription",
            assertions.Match.object_like(
                {
                    "Protocol": "email",
                    "Endpoint": "test@example.com",
                }
            ),
        )

    def test_no_email_subscription_when_not_configured(self):
        """Should not create email subscription when alarm_email is not set."""
        template = _create_monitoring_template()
        resources = template.find_resources("AWS::SNS::Subscription")
        assert len(resources) == 0


class TestMonitoringStackSnapshot:
    """Snapshot test for the entire MonitoringStack template."""

    def test_monitoring_stack_synthesizes_successfully(self):
        """MonitoringStack template should synthesize without errors."""
        template = _create_monitoring_template()
        json_template = template.to_json()
        assert "Resources" in json_template
        assert len(json_template["Resources"]) > 0

    def test_alarm_name_contains_scheduled_analysis(self):
        """Alarm should be named to identify the scheduled-analysis function."""
        template = _create_monitoring_template()
        template.has_resource_properties(
            "AWS::CloudWatch::Alarm",
            assertions.Match.object_like(
                {
                    "AlarmName": assertions.Match.string_like_regexp(
                        ".*scheduled-analysis.*"
                    ),
                }
            ),
        )
