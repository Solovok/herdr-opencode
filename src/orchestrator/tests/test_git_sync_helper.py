"""Tests for aligning a Syncthing-updated checkout to a source commit."""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "machine_helper" / "app.py"
spec = importlib.util.spec_from_file_location("machine_helper_app", MODULE_PATH)
helper = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(helper)


def git(cwd, *args):
    result = subprocess.run(
        [
            "git",
            "-c",
            "user.email=test@example.com",
            "-c",
            "user.name=Test",
            "-C",
            str(cwd),
            *args,
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def copy_worktree(source: Path, target: Path) -> None:
    for item in source.iterdir():
        if item.name == ".git":
            continue
        destination = target / item.name
        if item.is_dir():
            shutil.copytree(item, destination, dirs_exist_ok=True)
        else:
            shutil.copy2(item, destination)


@pytest.fixture
def repos(tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True)
    source = tmp_path / "source"
    subprocess.run(["git", "clone", str(origin), str(source)], check=True, capture_output=True)
    git(source, "checkout", "-b", "main")
    (source / "a.txt").write_text("one\n")
    git(source, "add", "a.txt")
    git(source, "commit", "-m", "one")
    git(source, "push", "-u", "origin", "main")
    first = git(source, "rev-parse", "HEAD")

    target = tmp_path / "target"
    subprocess.run(["git", "clone", str(origin), str(target)], check=True, capture_output=True)
    git(target, "checkout", "main")
    return origin, source, target, first


def test_sync_aligns_synced_worktree_to_source_commit(repos):
    origin, source, target, first = repos
    (source / "a.txt").write_text("two\n")
    (source / "b.txt").write_text("new\n")
    git(source, "add", "a.txt", "b.txt")
    git(source, "commit", "-m", "two")
    second = git(source, "rev-parse", "HEAD")
    git(source, "push", "origin", "main")

    copy_worktree(source, target)

    result = helper._git_sync(str(target), second, str(origin))
    assert result["status"] == "aligned"
    assert result["head"] == second
    assert git(target, "status", "--porcelain") == ""


def test_sync_falls_back_to_source_when_commit_is_not_on_origin(repos):
    origin, source, target, first = repos
    (source / "a.txt").write_text("unpushed\n")
    git(source, "add", "a.txt")
    git(source, "commit", "-m", "unpushed")
    second = git(source, "rev-parse", "HEAD")
    # Deliberately do not push: the target must fetch from the source path.
    copy_worktree(source, target)

    result = helper._git_sync(str(target), second, str(origin), str(source))
    assert result["status"] == "aligned"
    assert result["head"] == second
    assert git(target, "status", "--porcelain") == ""


def test_sync_refuses_local_content(repos):
    origin, source, target, first = repos
    (source / "a.txt").write_text("two\n")
    git(source, "add", "a.txt")
    git(source, "commit", "-m", "two")
    second = git(source, "rev-parse", "HEAD")
    git(source, "push", "origin", "main")
    copy_worktree(source, target)

    (target / "a.txt").write_text("local change\n")
    with pytest.raises(helper.HelperError) as caught:
        helper._git_sync(str(target), second, str(origin))
    assert "local changes not present" in str(caught.value)
    assert (target / "a.txt").read_text() == "local change\n"
    assert git(target, "rev-parse", "HEAD") == first


def test_sync_refuses_local_commits(repos):
    origin, source, target, first = repos
    (target / "local.txt").write_text("local\n")
    git(target, "add", "local.txt")
    git(target, "commit", "-m", "local commit")
    (source / "a.txt").write_text("two\n")
    git(source, "add", "a.txt")
    git(source, "commit", "-m", "two")
    second = git(source, "rev-parse", "HEAD")
    git(source, "push", "origin", "main")

    with pytest.raises(helper.HelperError) as caught:
        helper._git_sync(str(target), second, str(origin))
    assert "local commit" in str(caught.value)
