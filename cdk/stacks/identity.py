"""1Password Secrets Sync identity for this AWS account.

1Password assumes the role through SAML and writes the environment into
Secrets Manager. The metadata file and SAML subject come from the 1Password
environment page. They are not the turboheat files.
"""

from pathlib import Path
from typing import Any

import aws_cdk as cdk
from aws_cdk import Stack
from aws_cdk import aws_iam as iam
from constructs import Construct

PLAID_SECRET_NAME = "autobean/plaid"


class OnePasswordSyncStack(Stack):
    """SAML provider and role that let 1Password sync into this account."""

    def __init__(
        self,
        scope: Construct,
        id_: str,
        *,
        saml_subject: str,
        metadata_path: Path,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, id_, **kwargs)
        if not saml_subject.strip():
            raise ValueError("saml_subject is required")
        if not metadata_path.is_file():
            raise FileNotFoundError(metadata_path)

        provider = iam.SamlProvider(
            self,
            "OnePasswordSecretsSyncProvider",
            name="1PasswordSecretsSync",
            metadata_document=iam.SamlMetadataDocument.from_file(str(metadata_path)),
        )
        role = iam.Role(
            self,
            "OnePasswordSecretsSyncRole",
            role_name="1PasswordSecretsSyncRole",
            assumed_by=iam.FederatedPrincipal(
                provider.saml_provider_arn,
                {
                    "StringEquals": {
                        "SAML:aud": "https://signin.aws.amazon.com/saml",
                        "SAML:sub": saml_subject,
                    }
                },
                "sts:AssumeRoleWithSAML",
            ),
            description="Role used by 1Password to sync secrets into this account.",
        )
        role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "secretsmanager:ListSecrets",
                    "secretsmanager:CreateSecret",
                    "secretsmanager:PutSecretValue",
                    "secretsmanager:UpdateSecret",
                    "secretsmanager:DescribeSecret",
                    "secretsmanager:GetSecretValue",
                    "secretsmanager:TagResource",
                    "secretsmanager:UntagResource",
                    "secretsmanager:RestoreSecret",
                    "secretsmanager:DeleteSecret",
                ],
                resources=["*"],
            )
        )
        role.add_to_policy(
            iam.PolicyStatement(
                actions=["kms:GenerateDataKey", "kms:Decrypt"],
                resources=["*"],
            )
        )

        cdk.CfnOutput(self, "OnePasswordSamlProviderArn", value=provider.saml_provider_arn)
        cdk.CfnOutput(self, "OnePasswordSyncRoleArn", value=role.role_arn)
        cdk.CfnOutput(self, "PlaidSecretName", value=PLAID_SECRET_NAME)
