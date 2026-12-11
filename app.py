import os
from pathlib import Path

import aws_cdk as cdk

from cdk.stacks.book_archive import BookArchiveStack
from cdk.stacks.data_pipeline import DataPipelineStack
from cdk.stacks.identity import OnePasswordSyncStack
from cdk.stacks.invoicing import InvoicingStack
from cdk.target import deployment_environment

app = cdk.App()
env = deployment_environment()
DataPipelineStack(app, "AutoBeanDataPipeline", env=env)
InvoicingStack(app, "AutoBeanInvoicing", env=env)
BookArchiveStack(app, "AutoBeanBookArchive", env=env)

metadata_path = Path("data/1password/saml-metadata.xml")
saml_subject = str(
    app.node.try_get_context("samlSubject")
    or os.environ.get("SAML_SUBJECT")
    or ""
).strip()
if saml_subject:
    if not metadata_path.is_file():
        raise SystemExit(f"SAML metadata not found: {metadata_path}")
    OnePasswordSyncStack(
        app,
        "AutobeanIdentity",
        saml_subject=saml_subject,
        metadata_path=metadata_path,
    )

app.synth()
