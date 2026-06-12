"""CloudWatch monitoring stack for the AI Stock Trading Agent.

Creates log groups for all Lambda functions and alarms for scheduled-analysis
failures (Lambda timeout, runtime errors). Includes SNS topic for alarm
notifications.

Requirements: 15.6, 19.4, 19.5
"""

from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    aws_cloudwatch as cloudwatch,
    aws_cloudwatch_actions as cw_actions,
    aws_logs as logs,
    aws_sns as sns,
)
from constructs import Construct


class MonitoringStack(Stack):
    """CloudWatch log groups and alarms.

    Resources:
    - Log groups for all Lambda functions (30-day retention)
    - Alarm: scheduled-analysis failures (timeout + runtime errors)
    - SNS topic for alarm notifications (email endpoint configurable)
    """

    # Lambda function names matching the compute_stack definitions
    LAMBDA_FUNCTION_NAMES = [
        "api-portfolio",
        "api-recommendations",
        "api-approve",
        "api-reject",
        "api-performance",
        "api-market-trends",
        "api-agent-activity",
        "scheduled-analysis",
        "price-updater",
    ]

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        compute_stack: Stack,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self._compute_stack = compute_stack

        # --- SNS Topic for alarm notifications ---
        # Email endpoint is configurable via CDK context parameter 'alarm_email'
        self._alarm_topic = sns.Topic(
            self,
            "AlarmNotificationsTopic",
            topic_name="ai-stock-agent-alarm-notifications",
            display_name="AI Stock Trading Agent - Alarm Notifications",
        )

        # Subscribe email endpoint if provided via CDK context
        alarm_email = self.node.try_get_context("alarm_email")
        if alarm_email:
            sns.Subscription(
                self,
                "AlarmEmailSubscription",
                topic=self._alarm_topic,
                protocol=sns.SubscriptionProtocol.EMAIL,
                endpoint=alarm_email,
            )

        # Create log groups for all Lambda functions (30-day retention)
        self.log_groups: dict[str, logs.LogGroup] = {}
        for function_name in self.LAMBDA_FUNCTION_NAMES:
            log_group = logs.LogGroup(
                self,
                f"LogGroup-{function_name}",
                log_group_name=f"/aws/lambda/ai-stock-agent-{function_name}",
                retention=logs.RetentionDays.ONE_MONTH,
                removal_policy=RemovalPolicy.DESTROY,
            )
            self.log_groups[function_name] = log_group

        # Create alarm for scheduled-analysis failures
        # This alarm monitors Lambda errors (timeouts + runtime errors)
        # Requirement 19.5: Emit CloudWatch Alarm on failure
        self.scheduled_analysis_errors_alarm = self._create_scheduled_analysis_alarm()

        # --- Outputs ---
        CfnOutput(
            self,
            "AlarmTopicArn",
            value=self._alarm_topic.topic_arn,
            description="SNS topic ARN for alarm notifications",
        )

    @property
    def alarm_topic(self) -> sns.Topic:
        """The SNS topic for alarm notifications."""
        return self._alarm_topic

    def _create_scheduled_analysis_alarm(self) -> cloudwatch.Alarm:
        """Create CloudWatch alarm for scheduled-analysis Lambda failures.

        Monitors both Lambda timeout errors and runtime errors.
        Triggers when there is at least 1 error in 1 evaluation period.

        Requirements:
        - 15.6: CloudWatch captures all execution logs
        - 19.4: Record errors for each scheduled Agent run
        - 19.5: Emit CloudWatch Alarm on failure (timeout, runtime error)
        """
        # Metric for Lambda Errors (covers timeouts and runtime errors)
        errors_metric = cloudwatch.Metric(
            namespace="AWS/Lambda",
            metric_name="Errors",
            dimensions_map={
                "FunctionName": "ai-stock-agent-scheduled-analysis",
            },
            statistic="Sum",
            period=Duration.minutes(5),
        )

        alarm = cloudwatch.Alarm(
            self,
            "ScheduledAnalysisFailuresAlarm",
            alarm_name="ai-stock-agent-scheduled-analysis-failures",
            alarm_description=(
                "Alarm triggered when the scheduled-analysis Lambda function "
                "encounters errors (timeout or runtime errors). "
                "This indicates a failed analysis run that should be investigated."
            ),
            metric=errors_metric,
            threshold=1,
            evaluation_periods=1,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )

        # Send alarm notifications to the SNS topic
        alarm.add_alarm_action(cw_actions.SnsAction(self._alarm_topic))

        return alarm
