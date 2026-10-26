import json

from aws_cdk import App
from aws_cdk.assertions import Match, Template

from cdk.stacks.data_pipeline import DataPipelineStack


def _template() -> Template:
    app = App()
    stack = DataPipelineStack(app, "TestDataPipeline")
    return Template.from_stack(stack)


def test_pipeline_does_not_create_the_plaid_secret() -> None:
    template = _template()
    assert template.find_resources("AWS::SecretsManager::Secret") == {}
    rendered = json.dumps(template.to_json())
    assert "autobean/plaid" in rendered
    assert "SecretString" not in rendered
    assert "secret:autobean/*" not in rendered


def test_fetcher_reads_the_imported_plaid_secret_by_name() -> None:
    template = _template()
    functions = template.find_resources("AWS::Lambda::Function")
    assert len(functions) == 1
    variables = next(iter(functions.values()))["Properties"]["Environment"]["Variables"]
    assert variables["PLAID_SECRET_ARN"] == "autobean/plaid"
    rendered = json.dumps(template.to_json())
    assert "secretsmanager:GetSecretValue" in rendered
    assert "autobean/plaid" in rendered


def test_plaid_sync_has_hourly_schedule_and_dlq() -> None:
    template = _template()
    template.has_resource_properties(
        "AWS::Events::Rule",
        {"ScheduleExpression": "rate(1 hour)"},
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


def test_plaid_sync_has_cloudwatch_alarms() -> None:
    template = _template()
    alarms = template.find_resources("AWS::CloudWatch::Alarm")
    assert len(alarms) == 3

    # Errors alarm
    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "Errors",
            "Threshold": 1,
            "EvaluationPeriods": 1,
            "TreatMissingData": "notBreaching",
        },
    )
    # Throttles alarm
    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "Throttles",
            "Threshold": 1,
            "EvaluationPeriods": 1,
            "TreatMissingData": "notBreaching",
        },
    )
    # DLQ Messages visible alarm
    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "ApproximateNumberOfMessagesVisible",
            "Threshold": 1,
            "EvaluationPeriods": 1,
            "TreatMissingData": "notBreaching",
        },
    )
