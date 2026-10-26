from pathlib import Path

from aws_cdk import App
from aws_cdk.assertions import Match, Template

from cdk.stacks.invoicing import InvoicingStack

ROOT = Path(__file__).resolve().parents[1]


def test_invoice_function_is_a_container_image() -> None:
    app = App(context={"aws:cdk:bundling-stacks": []})
    stack = InvoicingStack(app, "TestInvoicing")
    template = Template.from_stack(stack)

    functions = template.find_resources("AWS::Lambda::Function")
    assert len(functions) == 1
    props = next(iter(functions.values()))["Properties"]
    assert props["PackageType"] == "Image"
    assert "Runtime" not in props
    assert "Handler" not in props
    assert props["Timeout"] == 120
    assert props["MemorySize"] == 1024
    variables = props["Environment"]["Variables"]
    assert "INVOICE_BUCKET" in variables
    assert variables["INVOICE_FROM_EMAIL"] == "mark@bizkite.net"
    assert variables["INVOICE_MAIL_TRANSPORT"] == "office365"
    assert variables["INVOICE_GRAPH_TENANT_ID"] == "c88be553-b873-43c6-9680-e8bfc14fe0c8"
    assert variables["INVOICE_GRAPH_CLIENT_ID"] == "fe87d8b3-74b9-49ca-aa19-ce4dbce1abc6"
    assert "INVOICE_GRAPH_CLIENT_SECRET" not in variables
    assert variables["INVOICE_TEMPLATE_DIR"] == "templates"
    template.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": ["ses:SendEmail", "ses:SendRawEmail"],
                                "Effect": "Allow",
                                "Resource": "*",
                            }
                        )
                    ]
                )
            }
        },
    )
    # EventBridge schedule rule and SQS DLQ
    template.has_resource_properties(
        "AWS::Events::Rule",
        {"ScheduleExpression": "cron(0 15 * * ? *)"},
    )
    template.has_resource_properties(
        "AWS::SQS::Queue",
        {"MessageRetentionPeriod": 1209600},
    )
    # Lambda function has dead letter config wired to SQS
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {"DeadLetterConfig": Match.object_like({"TargetArn": Match.any_value()})},
    )
    # CloudWatch alarms for Errors, Throttles, and DLQ message count
    alarms = template.find_resources("AWS::CloudWatch::Alarm")
    assert len(alarms) == 3

    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "Errors",
            "Threshold": 1,
            "EvaluationPeriods": 1,
            "TreatMissingData": "notBreaching",
        },
    )
    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "Throttles",
            "Threshold": 1,
            "EvaluationPeriods": 1,
            "TreatMissingData": "notBreaching",
        },
    )
    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "ApproximateNumberOfMessagesVisible",
            "Threshold": 1,
            "EvaluationPeriods": 1,
            "TreatMissingData": "notBreaching",
        },
    )


def test_dockerfile_has_the_lambda_runtime_and_render_deps() -> None:
    text = (ROOT / "Dockerfile").read_text()
    assert "public.ecr.aws/lambda/python:3.12" in text
    for package in ("pango", "harfbuzz", "fontconfig", "freetype", "glib2", "nodejs"):
        assert package in text
    assert "COPY src" in text
    assert "COPY templates" in text
    assert 'CMD ["src.invoice.handler.handler"]' in text
    assert "ENV INVOICE_FROM_EMAIL=mark@bizkite.net" in text
    assert "ENV INVOICE_MAIL_TRANSPORT=office365" in text
    assert "ENV INVOICE_GRAPH_CLIENT_ID=fe87d8b3-74b9-49ca-aa19-ce4dbce1abc6" in text
