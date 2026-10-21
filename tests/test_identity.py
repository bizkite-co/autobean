import json
from pathlib import Path

from aws_cdk import App
from aws_cdk.assertions import Match, Template

from cdk.stacks.identity import OnePasswordSyncStack

METADATA = """<?xml version="1.0"?>
<EntityDescriptor entityID="https://example.1password/saml" xmlns="urn:oasis:names:tc:SAML:2.0:metadata"/>
"""


def test_sync_role_trusts_only_the_1password_subject(tmp_path: Path) -> None:
    metadata = tmp_path / "saml-metadata.xml"
    metadata.write_text(METADATA, encoding="utf-8")
    app = App()
    stack = OnePasswordSyncStack(
        app,
        "TestIdentity",
        saml_subject="SUBJECT123",
        metadata_path=metadata,
    )
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::IAM::SAMLProvider",
        {"Name": "1PasswordSecretsSync"},
    )
    template.has_resource_properties(
        "AWS::IAM::Role",
        {
            "RoleName": "1PasswordSecretsSyncRole",
            "AssumeRolePolicyDocument": Match.object_like(
                {
                    "Statement": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "Action": "sts:AssumeRoleWithSAML",
                                    "Condition": {
                                        "StringEquals": {
                                            "SAML:aud": "https://signin.aws.amazon.com/saml",
                                            "SAML:sub": "SUBJECT123",
                                        }
                                    },
                                }
                            )
                        ]
                    )
                }
            ),
        },
    )
    rendered = json.dumps(template.to_json())
    assert "secretsmanager:CreateSecret" in rendered
    assert "secretsmanager:PutSecretValue" in rendered
    assert "SUBJECT123" in rendered
