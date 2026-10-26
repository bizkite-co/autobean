"""CDK CloudFormation snapshot and template regression tests."""

import json
import re
from pathlib import Path
from typing import Any, Mapping

from aws_cdk import App
from aws_cdk.assertions import Match, Template

from cdk.stacks.data_pipeline import DataPipelineStack
from cdk.stacks.invoicing import InvoicingStack

SNAPSHOT_DIR = Path(__file__).parent / "snapshots"


def normalize_template(template_dict: Mapping[str, Any]) -> dict[str, Any]:
    """Recursively mask dynamic CDK 64-char hex asset hashes for deterministic comparisons."""
    serialized = json.dumps(template_dict, indent=2, sort_keys=True)
    masked = re.sub(r"[a-f0-9]{64}", "HASH_MASKED_64", serialized)
    return json.loads(masked)  # type: ignore[no-any-return]


def test_data_pipeline_stack_matches_snapshot() -> None:
    app = App(context={"aws:cdk:bundling-stacks": []})
    stack = DataPipelineStack(app, "TestDataPipeline")
    synthesized = normalize_template(Template.from_stack(stack).to_json())

    snapshot_file = SNAPSHOT_DIR / "data_pipeline_snapshot.json"
    expected = json.loads(snapshot_file.read_text())

    assert synthesized == expected


def test_invoicing_stack_matches_snapshot() -> None:
    app = App(context={"aws:cdk:bundling-stacks": []})
    stack = InvoicingStack(app, "TestInvoicing")
    synthesized = normalize_template(Template.from_stack(stack).to_json())

    snapshot_file = SNAPSHOT_DIR / "invoicing_snapshot.json"
    expected = json.loads(snapshot_file.read_text())

    assert synthesized == expected


def test_data_pipeline_infrastructure_assertions() -> None:
    """Explicit assertions on DataPipelineStack resources: Lambda, S3, IAM, EventBridge, DLQ, CloudWatch."""
    app = App(context={"aws:cdk:bundling-stacks": []})
    stack = DataPipelineStack(app, "TestDataPipeline")
    template = Template.from_stack(stack)

    # 1. Lambda Function configuration
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Handler": "src.fetcher.handler.handler",
            "Runtime": "python3.12",
            "Timeout": 300,
            "MemorySize": 256,
            "Environment": {
                "Variables": {
                    "LEDGER_BUCKET": Match.any_value(),
                    "RAW_BUCKET": Match.any_value(),
                    "PLAID_SECRET_ARN": "autobean/plaid",
                }
            },
            "DeadLetterConfig": Match.object_like({"TargetArn": Match.any_value()}),
        },
    )

    # 2. S3 Buckets (Raw and Ledger)
    buckets = template.find_resources("AWS::S3::Bucket")
    assert len(buckets) == 2

    # Raw bucket with 90-day expiration lifecycle rule
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "LifecycleConfiguration": {
                "Rules": [
                    {
                        "ExpirationInDays": 90,
                        "Id": "ArchiveAfter90Days",
                        "Status": "Enabled",
                    }
                ]
            }
        },
    )

    # 3. SQS DLQ
    template.has_resource_properties(
        "AWS::SQS::Queue",
        {"MessageRetentionPeriod": 1209600},
    )

    # 4. EventBridge Schedule Rule
    template.has_resource_properties(
        "AWS::Events::Rule",
        {
            "ScheduleExpression": "rate(1 hour)",
            "State": "ENABLED",
            "Targets": Match.array_with(
                [
                    Match.object_like(
                        {
                            "Arn": Match.any_value(),
                            "DeadLetterConfig": Match.object_like({"Arn": Match.any_value()}),
                        }
                    )
                ]
            ),
        },
    )

    # 5. CloudWatch Alarms (Errors, Throttles, DLQ messages)
    alarms = template.find_resources("AWS::CloudWatch::Alarm")
    assert len(alarms) == 3


def test_invoicing_infrastructure_assertions() -> None:
    """Explicit assertions on InvoicingStack resources: Container Lambda, S3, IAM, EventBridge, DLQ, CloudWatch."""
    app = App(context={"aws:cdk:bundling-stacks": []})
    stack = InvoicingStack(app, "TestInvoicing")
    template = Template.from_stack(stack)

    # 1. Container Lambda Function configuration
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "PackageType": "Image",
            "Timeout": 120,
            "MemorySize": 1024,
            "Environment": {
                "Variables": {
                    "INVOICE_BUCKET": Match.any_value(),
                    "INVOICE_FROM_EMAIL": "mark@bizkite.net",
                    "INVOICE_MAIL_TRANSPORT": "office365",
                    "INVOICE_GRAPH_TENANT_ID": "c88be553-b873-43c6-9680-e8bfc14fe0c8",
                    "INVOICE_GRAPH_CLIENT_ID": "fe87d8b3-74b9-49ca-aa19-ce4dbce1abc6",
                    "INVOICE_TEMPLATE_DIR": "templates",
                }
            },
            "DeadLetterConfig": Match.object_like({"TargetArn": Match.any_value()}),
        },
    )

    # 2. S3 Bucket
    buckets = template.find_resources("AWS::S3::Bucket")
    assert len(buckets) == 1

    # 3. SQS DLQ
    template.has_resource_properties(
        "AWS::SQS::Queue",
        {"MessageRetentionPeriod": 1209600},
    )

    # 4. EventBridge Daily Schedule Rule
    template.has_resource_properties(
        "AWS::Events::Rule",
        {
            "ScheduleExpression": "cron(0 13 * * ? *)",
            "State": "ENABLED",
            "Targets": Match.array_with(
                [
                    Match.object_like(
                        {
                            "Arn": Match.any_value(),
                            "DeadLetterConfig": Match.object_like({"Arn": Match.any_value()}),
                        }
                    )
                ]
            ),
        },
    )

    # 5. CloudWatch Alarms (Errors, Throttles, DLQ messages)
    alarms = template.find_resources("AWS::CloudWatch::Alarm")
    assert len(alarms) == 3

    # 6. Outputs
    template.has_output("InvoiceBucketName", {})
    template.has_output("InvoiceFunctionName", {})
    template.has_output("InvoiceDlqArn", {})
