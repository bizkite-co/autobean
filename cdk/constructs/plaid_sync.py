from aws_cdk import Duration
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_sqs as sqs
from constructs import Construct


class PlaidSync(Construct):
    def __init__(
        self,
        scope: Construct,
        id_: str,
        *,
        raw_bucket: s3.Bucket,
        ledger_bucket: s3.Bucket,
        plaid_secret: secretsmanager.ISecret,
    ):
        super().__init__(scope, id_)

        self.dlq = sqs.Queue(
            self,
            "PlaidSyncDLQ",
            retention_period=Duration.days(14),
        )

        self.function = lambda_.Function(
            self,
            "Function",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="src.fetcher.handler.handler",
            code=lambda_.Code.from_asset("src"),
            timeout=Duration.minutes(5),
            memory_size=256,
            dead_letter_queue=self.dlq,
            environment={
                "RAW_BUCKET": raw_bucket.bucket_name,
                "LEDGER_BUCKET": ledger_bucket.bucket_name,
                # GetSecretValue accepts the name. The imported ARN has a
                # suffix wildcard, which is only valid in the IAM policy.
                "PLAID_SECRET_ARN": plaid_secret.secret_name,
            },
        )

        raw_bucket.grant_write(self.function)
        ledger_bucket.grant_read_write(self.function)
        plaid_secret.grant_read(self.function)

        self.schedule = events.Rule(
            self,
            "Schedule",
            schedule=events.Schedule.rate(Duration.hours(1)),
            targets=[targets.LambdaFunction(self.function, dead_letter_queue=self.dlq)],
        )

        self.errors_alarm = cloudwatch.Alarm(
            self,
            "ErrorsAlarm",
            metric=self.function.metric_errors(period=Duration.minutes(5)),
            threshold=1,
            evaluation_periods=1,
            alarm_description="Alarm when PlaidSync Lambda encounters errors",
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )

        self.throttles_alarm = cloudwatch.Alarm(
            self,
            "ThrottlesAlarm",
            metric=self.function.metric_throttles(period=Duration.minutes(5)),
            threshold=1,
            evaluation_periods=1,
            alarm_description="Alarm when PlaidSync Lambda is throttled",
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )

        self.dlq_alarm = cloudwatch.Alarm(
            self,
            "DLQAlarm",
            metric=self.dlq.metric_approximate_number_of_messages_visible(period=Duration.minutes(5)),
            threshold=1,
            evaluation_periods=1,
            alarm_description="Alarm when PlaidSync DLQ has unprocessed messages",
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
