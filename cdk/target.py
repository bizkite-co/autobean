"""The AWS account a CDK command may change.

``production`` is account 227046208770. ``sandbox`` is account 143544032553.
The region is us-east-1. ``make diff`` and ``make deploy`` refuse to continue
when the caller is a different account.
"""

from __future__ import annotations

import subprocess
import sys

from aws_cdk import Environment

from src.books import autobean_context

REGION = "us-east-1"
ACCOUNTS = {
    "production": "227046208770",
    "sandbox": "143544032553",
}


def deployment_environment() -> Environment:
    """Account and region for the current ``AUTOBEAN_CONTEXT``."""
    context = autobean_context()
    if not context:
        raise SystemExit("AUTOBEAN_CONTEXT is unset. Open a checkout so direnv selects the account.")
    return Environment(account=ACCOUNTS[context], region=REGION)


def require_caller(account_id: str) -> None:
    """Stop when ``account_id`` is not the account for this context."""
    context = autobean_context()
    if not context:
        raise SystemExit("AUTOBEAN_CONTEXT is unset. Open a checkout so direnv selects the account.")
    expected = ACCOUNTS[context]
    actual = account_id.strip()
    if actual != expected:
        raise SystemExit(
            f"This shell is {context} and deploys to account {expected}. The AWS caller is account {actual}."
        )


def toolkit_destination(account_id: str) -> str:
    """CDK environment URL, for example ``aws://227046208770/us-east-1``."""
    return f"aws://{account_id.strip()}/{REGION}"


def main() -> None:
    """Check the current AWS caller, then print the context and account.

    ``--destination`` prints only the CDK environment URL. Make recipes use
    that form because ``/bin/sh`` has no Bash process substitution.
    """
    result = subprocess.run(
        ["aws", "sts", "get-caller-identity", "--query", "Account", "--output", "text"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        sys.stderr.write(result.stderr or "aws sts get-caller-identity failed.\n")
        raise SystemExit(result.returncode or 1)
    account_id = result.stdout.strip()
    require_caller(account_id)
    if "--destination" in sys.argv[1:]:
        print(toolkit_destination(account_id))
        return
    print(f"{autobean_context()} {account_id} {REGION}")


if __name__ == "__main__":
    main()
