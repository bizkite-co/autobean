"""Private, versioned bucket for the local book.

``ab sync`` uploads the book home, ``~/.local/share/abean`` or
``~/.local/share/abean-uat``. A new account directory beside the ledger,
such as vendor accounts, is included. Git worktrees under ``.gwt`` and the
rest of the program stay out.
The name is ``{AUTOBEAN_ACCOUNT}-abean-books-prod`` or
``{AUTOBEAN_ACCOUNT}-abean-books-uat``.
Objects are kept. The bucket is private, versioned, encrypted, and SSL-only.
"""

from typing import Any

import aws_cdk as cdk
from aws_cdk import RemovalPolicy, Stack
from aws_cdk import aws_s3 as s3
from constructs import Construct

from src.books import book_bucket_name


class BookArchiveStack(Stack):
    """One S3 bucket for the book that belongs to this account."""

    def __init__(self, scope: Construct, id_: str, **kwargs: Any) -> None:
        super().__init__(scope, id_, **kwargs)
        bucket = s3.Bucket(
            self,
            "BookArchive",
            bucket_name=book_bucket_name(Stack.of(self).account),
            versioned=True,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.RETAIN,
        )
        cdk.CfnOutput(self, "BookArchiveBucketName", value=bucket.bucket_name)
