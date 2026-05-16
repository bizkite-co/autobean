from aws_cdk import Duration
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from constructs import Construct


class PlaidSync(Construct):
    def __init__(
        self,
        scope: Construct,
        id_: str,
        *,
        raw_bucket: s3.Bucket,
        ledger_bucket: s3.Bucket,
    ):
        super().__init__(scope, id_)

        self.function = lambda_.Function(
            self,
            "Function",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="src.fetcher.handler.handler",
            code=lambda_.Code.from_asset("src"),
            timeout=Duration.minutes(5),
            memory_size=256,
            environment={
                "RAW_BUCKET": raw_bucket.bucket_name,
                "LEDGER_BUCKET": ledger_bucket.bucket_name,
            },
        )

        raw_bucket.grant_write(self.function)
        ledger_bucket.grant_read_write(self.function)
        self.function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["secretsmanager:GetSecretValue"],
                resources=[
                    f"arn:aws:secretsmanager:{self.function.env.region}:{self.function.env.account}:secret:autobean/*"
                ],
            )
        )

        self.schedule = events.Rule(
            self,
            "Schedule",
            schedule=events.Schedule.rate(Duration.hours(1)),
            targets=[targets.LambdaFunction(self.function)],
        )
