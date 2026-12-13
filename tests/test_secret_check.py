"""Exercise the pre-commit scanner in an isolated Git repository."""

import subprocess
from pathlib import Path
from urllib.parse import quote

import pytest

from scripts.check_secrets import check, check_history, git_executable


@pytest.mark.parametrize("key_name", ["JOOBLE_API_KEY", "JOOBLE_INDIA_API_KEY"])
def test_scan_includes_tracked_and_untracked_but_respects_ignores(
    tmp_path: Path, key_name: str
) -> None:
    """Ignore local credentials and caches while catching leaks in distributable files."""
    git = git_executable()
    subprocess.run([git, "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text(".env\n.cache/\n")
    (tmp_path / ".env").write_text(f"{key_name}=fake-fixture-credential\n")
    cache = tmp_path / ".cache"
    cache.mkdir()
    (cache / "test").write_text("fake-fixture-credential")
    assert check(tmp_path)
    report = tmp_path / "report.md"
    report.write_text("fake-fixture-credential")
    assert not check(tmp_path)
    subprocess.run([git, "add", "report.md"], cwd=tmp_path, check=True)
    assert not check(tmp_path)
    report.write_text("redacted")
    assert not check(tmp_path)
    subprocess.run([git, "add", "report.md"], cwd=tmp_path, check=True)
    assert check(tmp_path)


def test_scan_rejects_url_encoded_credential(tmp_path: Path) -> None:
    """Catch an encoded provider key before it reaches an exported sample or commit."""
    git = git_executable()
    subprocess.run([git, "init", "-q", str(tmp_path)], check=True)
    key = "jooble-key/with+symbols"
    (tmp_path / ".env").write_text(f"JOOBLE_INDIA_API_KEY={key}\n")
    (tmp_path / "sample.md").write_text(quote(key, safe=""))
    assert not check(tmp_path)


def test_history_scan_finds_a_removed_credential_without_printing_it(tmp_path: Path) -> None:
    """Check commit diffs as well as the current worktree before publishing a sample."""
    git = git_executable()
    subprocess.run([git, "init", "-q", str(tmp_path)], check=True)
    subprocess.run([git, "-C", str(tmp_path), "config", "user.name", "Offline Test"], check=True)
    subprocess.run(
        [git, "-C", str(tmp_path), "config", "user.email", "offline@example.invalid"],
        check=True,
    )
    (tmp_path / ".gitignore").write_text(".env\n")
    key = "jooble-key-from-history-98765"
    (tmp_path / ".env").write_text(f"JOOBLE_INDIA_API_KEY={key}\n")
    sample = tmp_path / "sample.md"
    sample.write_text(key)
    subprocess.run([git, "-C", str(tmp_path), "add", "sample.md"], check=True)
    subprocess.run([git, "-C", str(tmp_path), "commit", "-qm", "docs: add sample"], check=True)
    sample.write_text("redacted")
    subprocess.run([git, "-C", str(tmp_path), "add", "sample.md"], check=True)
    subprocess.run([git, "-C", str(tmp_path), "commit", "-qm", "fix: redact sample"], check=True)

    assert check(tmp_path)
    assert not check_history(tmp_path)
