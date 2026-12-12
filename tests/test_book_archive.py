"""The book archive bucket keeps every version and is not public."""

from aws_cdk import App, Environment
from aws_cdk.assertions import Template

from cdk.stacks.book_archive import BookArchiveStack


def test_book_archive_is_a_private_versioned_bucket(monkeypatch) -> None:
    monkeypatch.setenv("AUTOBEAN_ACCOUNT", "bizkite")
    app = App()
    stack = BookArchiveStack(
        app,
        "AutoBeanBookArchive",
        env=Environment(account="227046208770", region="us-east-1"),
    )
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::S3::Bucket", 1)
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "BucketName": "bizkite-abean-books-prod",
            "VersioningConfiguration": {"Status": "Enabled"},
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            },
            "BucketEncryption": {
                "ServerSideEncryptionConfiguration": [
                    {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
                ]
            },
        },
    )
    bucket = template.find_resources("AWS::S3::Bucket")
    assert "LifecycleConfiguration" not in next(iter(bucket.values()))["Properties"]
    assert "BookArchiveBucketName" in template.to_json()["Outputs"]
    deletion = next(iter(bucket.values()))
    assert deletion.get("DeletionPolicy") == "Retain"
    assert deletion.get("UpdateReplacePolicy") == "Retain"
