"""Exercise the pre-commit scanner in an isolated Git repository."""

import subprocess
from pathlib import Path

import pytest

from scripts.check_secrets import check


@pytest.mark.parametrize("key_name", ["JOOBLE_API_KEY", "JOOBLE_INDIA_API_KEY"])
def test_scan_includes_tracked_and_untracked_but_respects_ignores(
    tmp_path: Path, key_name: str
) -> None:
    """Ignore local credentials and caches while catching leaks in distributable files."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text(".env\n.cache/\n")
    (tmp_path / ".env").write_text(f"{key_name}=fake-fixture-credential\n")
    cache = tmp_path / ".cache"
    cache.mkdir()
    (cache / "test").write_text("fake-fixture-credential")
    assert check(tmp_path)
    report = tmp_path / "report.md"
    report.write_text("fake-fixture-credential")
    assert not check(tmp_path)
    subprocess.run(["git", "add", "report.md"], cwd=tmp_path, check=True)
    assert not check(tmp_path)
    report.write_text("redacted")
    assert not check(tmp_path)
    subprocess.run(["git", "add", "report.md"], cwd=tmp_path, check=True)
    assert check(tmp_path)
