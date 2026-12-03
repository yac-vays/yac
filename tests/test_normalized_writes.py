"""
Stored files in another layout than YAC writes: an edit commits the layout
change separately (before the user's change), and reads hand out the
normalized YAML.
"""

import subprocess

import pytest

from app.lib import git
from app.lib import yaml as Y
from app.model.err import RepoError
from app.model.plg import CommitMsg

from tests.lib_git_direct import DETAILS, USER, repo  # noqa: F401  (fixture)


def _log(cwd, n):
    return subprocess.run(
        ["git", "log", "--format=%s", f"-{n}"],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.splitlines()


def _show(cwd, rev):
    return subprocess.run(
        ["git", "show", rev], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


# ----- yaml.normalize -----


def test_normalize_produces_yacs_layout_and_is_idempotent():
    raw = "a: { b: 1 }   \nl:\n      - x\n# note\nc:\n"
    out = Y.normalize(raw)
    assert out == "---\na: {b: 1}\nl:\n  - x\n# note\nc: null\n"
    assert Y.normalize(out) == out
    assert Y._data_equal(Y.load(raw), Y.load(out))


@pytest.mark.parametrize("text", ["", "a: [\n", "a: 1\na: 2\n"])
def test_normalize_keeps_what_it_cannot_parse(text):
    assert Y.normalize(text) == text


def test_normalize_keeps_text_whose_data_would_change(monkeypatch):
    monkeypatch.setattr(Y, "dump", lambda data: "---\nother: 1\n")
    assert Y.normalize("only_here: 1\n") == "only_here: 1\n"


# ----- git_direct: two commits -----


async def test_edit_commits_the_normalization_first(repo, tmp_path):  # noqa: F811
    async with repo.writer(USER) as untyped:
        diff = await untyped.session(DETAILS).write(
            "host", "a", "cpu: 4\n", "---\ncpu: 5\n", CommitMsg()
        )
    remote = tmp_path / "remote.git"
    assert _log(remote, 2) == [
        "[YAC] Edited hosts/a.yml",
        "[YAC] Normalized formatting of hosts/a.yml ...",
    ]
    normalization = _show(remote, "HEAD~1")
    assert "+---\n cpu: 4\n" in normalization
    assert "Layout only, no data change." in normalization
    edit = _show(remote, "HEAD")
    assert "-cpu: 4\n+cpu: 5\n" in edit and "+---" not in edit
    # the returned patch shows the user's change only, too
    assert "-cpu: 4" in diff.patch and "+cpu: 5" in diff.patch
    assert "+---" not in diff.patch


async def test_edit_that_only_normalizes_is_one_commit(repo, tmp_path):  # noqa: F811
    async with repo.writer(USER) as untyped:
        await untyped.session(DETAILS).write(
            "host", "a", "cpu: 4\n", "---\ncpu: 4\n", CommitMsg()
        )
    assert _log(tmp_path / "remote.git", 2) == ["[YAC] Edited hosts/a.yml", "init"]


async def test_rename_commits_the_normalization_first(repo, tmp_path):  # noqa: F811
    async with repo.writer(USER) as untyped:
        diff = await untyped.session(DETAILS).write_rename(
            "host", "b", "z", "cpu: 8\n", "---\ncpu: 9\n", CommitMsg()
        )
    assert _log(tmp_path / "remote.git", 2) == [
        "[YAC] Edited hosts/z.yml (renamed from b)",
        "[YAC] Normalized formatting of hosts/b.yml ...",
    ]
    assert "+---" not in diff.patch


async def test_failed_push_drops_both_commits(repo, monkeypatch, tmp_path):  # noqa: F811
    head = await repo._get_hash()

    async def push(self, *args, **kwargs):
        raise git.GitError("! [remote rejected] main -> main (hook declined)", returncode=1)

    monkeypatch.setattr(git.Repo, "push", push)
    with pytest.raises(RepoError):
        async with repo.writer(USER) as untyped:
            await untyped.session(DETAILS).write(
                "host", "a", "cpu: 4\n", "---\ncpu: 5\n", CommitMsg()
            )
    assert await repo._get_hash() == head
    assert await repo._get("host", "a", DETAILS) == "cpu: 4\n"
    assert _log(tmp_path / "remote.git", 1) == ["init"]
