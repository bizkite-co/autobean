import aws_cdk as cdk
from aws_cdk import Duration, Stack
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from constructs import Construct


class InvoicingStack(Stack):
    def __init__(self, scope: Construct, id_: str, **kwargs):
        super().__init__(scope, id_, **kwargs)

        invoice_bucket = s3.Bucket(
            self,
            "InvoiceStorage",
        )

        invoice_func = lambda_.Function(
            self,
            "InvoiceGenerator",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="src.invoice.handler.handler",
            code=lambda_.Code.from_asset("src"),
            timeout=Duration.minutes(2),
            memory_size=256,
            environment={
                "INVOICE_BUCKET": invoice_bucket.bucket_name,
            },
        )

        invoice_bucket.grant_write(invoice_func)
        invoice_func.add_to_role_policy(
            iam.PolicyStatement(
                actions=["ses:SendEmail", "ses:SendRawEmail"],
                resources=["*"],
            )
        )

        cdk.CfnOutput(self, "InvoiceBucketName", value=invoice_bucket.bucket_name)
        cdk.CfnOutput(self, "InvoiceFunctionName", value=invoice_func.function_name)
