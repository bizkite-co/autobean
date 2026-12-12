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


def test_where_parses_worktree_porcelain() -> None:
    from pathlib import Path

    from cdk.where import parse_worktrees

    rows = parse_worktrees(
        "\n".join(
            [
                "worktree /repo",
                "HEAD abc123",
                "branch refs/heads/uat",
                "",
                "worktree /repo/.gwt/main",
                "HEAD abc123",
                "detached",
            ]
        )
    )
    assert rows[0] == (Path("/repo"), "uat", "abc123")
    assert rows[1][1:] == ("detached", "abc123")


def test_where_names_both_checkouts_and_the_account() -> None:
    from pathlib import Path

    from cdk.where import Checkout, render

    text = render(
        [
            Checkout(Path("/repo"), "uat", "abc123def456", 0),
            Checkout(Path("/repo/.gwt/main"), "main", "fff999aaa111", 2),
        ],
        "production",
        "bizkite-abean-books-prod",
    )
    assert "uat" in text
    assert "main" in text
    assert "clean" in text
    assert "dirty (2 files)" in text
    assert "commits differ" in text
    assert "context production" in text
    assert "account 227046208770" in text
    assert "bucket bizkite-abean-books-prod" in text


def test_where_leaves_the_bucket_unset_without_a_context() -> None:
    from cdk.where import render

    text = render([], "")
    assert "context unset" in text
    assert "account unset" in text
    assert "bucket unset" in text


def test_toolkit_destination_is_the_cdk_environment_url() -> None:
    assert toolkit_destination("227046208770") == "aws://227046208770/us-east-1"


def test_deploy_refuses_an_unset_context(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    with pytest.raises(SystemExit, match="AUTOBEAN_CONTEXT"):
        deployment_environment()
