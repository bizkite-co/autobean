import aws_cdk as cdk
from aws_cdk import Duration, Stack
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from constructs import Construct


class DataPipelineStack(Stack):
    def __init__(self, scope: Construct, id_: str, **kwargs):
        super().__init__(scope, id_, **kwargs)

        raw_bucket = s3.Bucket(
            self,
            "RawData",
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="ArchiveAfter90Days",
                    expiration=Duration.days(90),
                )
            ],
        )

        ledger_bucket = s3.Bucket(
            self,
            "LedgerArchive",
        )

        fetcher_func = lambda_.Function(
            self,
            "PlaidFetcher",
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

        raw_bucket.grant_write(fetcher_func)
        ledger_bucket.grant_read_write(fetcher_func)
        fetcher_func.add_to_role_policy(
            iam.PolicyStatement(
                actions=["secretsmanager:GetSecretValue"],
                resources=[f"arn:aws:secretsmanager:{self.region}:{self.account}:secret:autobean/*"],
            )
        )

        schedule = events.Rule(
            self,
            "HourlySync",
            schedule=events.Schedule.rate(Duration.hours(1)),
            targets=[targets.LambdaFunction(fetcher_func)],
        )

        cdk.CfnOutput(self, "RawBucketName", value=raw_bucket.bucket_name)
        cdk.CfnOutput(self, "LedgerBucketName", value=ledger_bucket.bucket_name)
        cdk.CfnOutput(self, "FetcherFunctionName", value=fetcher_func.function_name)
