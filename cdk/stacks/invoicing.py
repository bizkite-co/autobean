from typing import Any

import aws_cdk as cdk
from aws_cdk import Duration, Stack
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sqs as sqs
from constructs import Construct

from src.invoice.settings import (
    INVOICE_FROM_EMAIL,
    INVOICE_GRAPH_CLIENT_ID,
    INVOICE_GRAPH_TENANT_ID,
    INVOICE_MAIL_TRANSPORT,
)


class InvoicingStack(Stack):
    def __init__(self, scope: Construct, id_: str, **kwargs: Any) -> None:
        super().__init__(scope, id_, **kwargs)

        invoice_bucket = s3.Bucket(
            self,
            "InvoiceStorage",
        )

        # SQS Dead-Letter Queue for failed invoice generation / dispatch
        self.invoice_dlq = sqs.Queue(
            self,
            "InvoiceDLQ",
            retention_period=Duration.days(14),
        )

        self.invoice_func = lambda_.DockerImageFunction(
            self,
            "InvoiceGenerator",
            code=lambda_.DockerImageCode.from_image_asset("."),
            timeout=Duration.minutes(2),
            memory_size=1024,
            dead_letter_queue=self.invoice_dlq,
            environment={
                "INVOICE_BUCKET": invoice_bucket.bucket_name,
                "INVOICE_FROM_EMAIL": INVOICE_FROM_EMAIL,
                "INVOICE_MAIL_TRANSPORT": INVOICE_MAIL_TRANSPORT,
                "INVOICE_GRAPH_TENANT_ID": INVOICE_GRAPH_TENANT_ID,
                "INVOICE_GRAPH_CLIENT_ID": INVOICE_GRAPH_CLIENT_ID,
                "INVOICE_TEMPLATE_DIR": "templates",
            },
        )

        invoice_bucket.grant_read_write(self.invoice_func)
        # The ses transport uses this policy. The default transport is office365.
        self.invoice_func.add_to_role_policy(
            iam.PolicyStatement(
                actions=["ses:SendEmail", "ses:SendRawEmail"],
                resources=["*"],
            )
        )

        # Scheduled EventBridge rule: runs daily at 13:00 UTC (9:00 AM ET / 8:00 AM CT)
        self.schedule = events.Rule(
            self,
            "DailyInvoiceSchedule",
            schedule=events.Schedule.cron(minute="0", hour="13"),
            targets=[targets.LambdaFunction(self.invoice_func, dead_letter_queue=self.invoice_dlq)],
        )

        # CloudWatch Alarms for monitoring failures, throttles, and DLQ messages
        self.errors_alarm = cloudwatch.Alarm(
            self,
            "InvoiceErrorsAlarm",
            metric=self.invoice_func.metric_errors(period=Duration.minutes(5)),
            threshold=1,
            evaluation_periods=1,
            alarm_description="Alarm when InvoiceGenerator Lambda encounters errors",
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )

        self.throttles_alarm = cloudwatch.Alarm(
            self,
            "InvoiceThrottlesAlarm",
            metric=self.invoice_func.metric_throttles(period=Duration.minutes(5)),
            threshold=1,
            evaluation_periods=1,
            alarm_description="Alarm when InvoiceGenerator Lambda is throttled",
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )

        self.dlq_alarm = cloudwatch.Alarm(
            self,
            "InvoiceDLQAlarm",
            metric=self.invoice_dlq.metric_approximate_number_of_messages_visible(period=Duration.minutes(5)),
            threshold=1,
            evaluation_periods=1,
            alarm_description="Alarm when Invoice DLQ has unprocessed messages",
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )

        cdk.CfnOutput(self, "InvoiceBucketName", value=invoice_bucket.bucket_name)
        cdk.CfnOutput(self, "InvoiceFunctionName", value=self.invoice_func.function_name)
        cdk.CfnOutput(self, "InvoiceDlqArn", value=self.invoice_dlq.queue_arn)
