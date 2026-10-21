from typing import Any

import aws_cdk as cdk
from aws_cdk import Duration, Stack
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from cdk.constructs.plaid_sync import PlaidSync
from cdk.stacks.identity import PLAID_SECRET_NAME


class DataPipelineStack(Stack):
    def __init__(self, scope: Construct, id_: str, **kwargs: Any) -> None:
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

        # 1Password creates this secret. CloudFormation must not create it,
        # or the sync refuses the name and a later deploy can overwrite it.
        plaid_secret = secretsmanager.Secret.from_secret_name_v2(
            self,
            "PlaidCredentials",
            PLAID_SECRET_NAME,
        )

        sync = PlaidSync(
            self,
            "PlaidSync",
            raw_bucket=raw_bucket,
            ledger_bucket=ledger_bucket,
            plaid_secret=plaid_secret,
        )

        cdk.CfnOutput(self, "RawBucketName", value=raw_bucket.bucket_name)
        cdk.CfnOutput(self, "LedgerBucketName", value=ledger_bucket.bucket_name)
        cdk.CfnOutput(self, "FetcherFunctionName", value=sync.function.function_name)
        cdk.CfnOutput(self, "PlaidSecretArn", value=plaid_secret.secret_arn)
