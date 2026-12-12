"""Show both checkouts and the account this shell would deploy to."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from cdk.target import ACCOUNTS
from src.books import autobean_context, book_bucket_name


@dataclass(frozen=True)
class Checkout:
    path: Path
    branch: str
    commit: str
    dirty: int


def parse_worktrees(text: str) -> list[tuple[Path, str, str]]:
    """Paths, branch names, and commits from ``git worktree list --porcelain``."""
    found: list[tuple[Path, str, str]] = []
    path: Path | None = None
    commit = ""
    branch = "detached"
    for line in text.splitlines():
        if line.startswith("worktree "):
            if path is not None:
                found.append((path, branch, commit))
            path = Path(line.removeprefix("worktree ").strip())
            commit = ""
            branch = "detached"
        elif line.startswith("HEAD "):
            commit = line.removeprefix("HEAD ").strip()
        elif line.startswith("branch "):
            branch = line.removeprefix("branch ").strip().removeprefix("refs/heads/")
    if path is not None:
        found.append((path, branch, commit))
    return found


def render(checkouts: list[Checkout], context: str, bucket: str = "") -> str:
    """One line per checkout, then the context, account, and book bucket."""
    lines = [
        f"{item.branch:<12} {item.commit[:12]:<12} {_dirty(item.dirty):<10} {item.path}"
        for item in checkouts
    ]
    commits = {item.commit for item in checkouts}
    if len(checkouts) >= 2 and len(commits) == 1:
        lines.append("same commit")
    elif len(commits) > 1:
        lines.append("commits differ")
    if not context:
        lines.append("context unset")
        lines.append("account unset")
    else:
        lines.append(f"context {context}")
        lines.append(f"account {ACCOUNTS[context]}")
    lines.append(f"bucket {bucket}" if bucket else "bucket unset")
    return "\n".join(lines)


def _dirty(count: int) -> str:
    if count == 0:
        return "clean"
    noun = "file" if count == 1 else "files"
    return f"dirty ({count} {noun})"


def _git(path: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def collect() -> list[Checkout]:
    """Every worktree of this repository."""
    rows = parse_worktrees(_git(Path.cwd(), "worktree", "list", "--porcelain"))
    checkouts: list[Checkout] = []
    for path, branch, commit in rows:
        dirty = len([line for line in _git(path, "status", "--porcelain").splitlines() if line.strip()])
        checkouts.append(Checkout(path, branch, commit, dirty))
    return checkouts


def current_bucket() -> str:
    """Book bucket for this shell. Empty when the context or account name is unset."""
    if not autobean_context():
        return ""
    try:
        return book_bucket_name()
    except ValueError:
        return ""


def main() -> None:
    print(render(collect(), autobean_context(), current_bucket()))


if __name__ == "__main__":
    main()
