import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "check_names.py"


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
                       cwd=tmp_path, check=True, capture_output=True)

    def check(names="Zebra Harbor Capital"):
        env = {**os.environ, "HOME": str(tmp_path), "BLOCKED_NAMES": names}
        return subprocess.run([sys.executable, SCRIPT], cwd=tmp_path, env=env, capture_output=True, text=True)

    git("init", "-q")
    (tmp_path / "a.txt").write_text("hello")
    git("add", "a.txt")
    git("commit", "-qm", "first")
    return tmp_path, git, check


def test_clean_repo_passes(repo):
    assert repo[2]().returncode == 0


def test_no_list_fails(repo):
    assert repo[2]("").returncode == 2


@pytest.mark.parametrize("text", ["zebra harbor capital", "ZEBRA_HARBOR-Capital", "ZebraHarborCapital"])
def test_names_are_caught_and_not_repeated(repo, text):
    path, git, check = repo
    (path / "b.txt").write_text(f"See {text}.")
    git("add", "b.txt")
    result = check()
    assert result.returncode == 1 and "b.txt" in result.stdout and "zebra" not in result.stdout.lower()


def test_names_deleted_later_are_still_caught_in_history(repo):
    path, git, check = repo
    (path / "b.txt").write_text("Zebra Harbor Capital")
    git("add", "b.txt")
    git("commit", "-qm", "add")
    git("rm", "-q", "b.txt")
    git("commit", "-qm", "remove")
    assert check().returncode == 1


def test_commit_messages_are_checked(repo):
    _, git, check = repo
    git("commit", "-q", "--allow-empty", "-m", "Work for Zebra Harbor Capital")
    assert check().returncode == 1
