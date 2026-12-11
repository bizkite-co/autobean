"""CDK deploys only to the account selected by AUTOBEAN_CONTEXT."""

import pytest

from cdk.target import ACCOUNTS, deployment_environment, require_caller, toolkit_destination


def test_production_context_selects_the_prod_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    env = deployment_environment()
    assert env.account == ACCOUNTS["production"]
    assert env.account == "227046208770"
    assert env.region == "us-east-1"
    require_caller("227046208770")


def test_sandbox_context_selects_the_uat_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "uat")
    env = deployment_environment()
    assert env.account == "143544032553"
    require_caller("143544032553")


def test_deploy_refuses_the_other_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    with pytest.raises(SystemExit, match="143544032553"):
        require_caller("143544032553")


def test_toolkit_destination_is_the_cdk_environment_url() -> None:
    assert toolkit_destination("227046208770") == "aws://227046208770/us-east-1"


def test_deploy_refuses_an_unset_context(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    with pytest.raises(SystemExit, match="AUTOBEAN_CONTEXT"):
        deployment_environment()
