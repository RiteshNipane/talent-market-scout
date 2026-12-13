"""Check files eligible for commit against the actual local provider credentials."""

import os
import shutil
import subprocess
import sys
import argparse
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from dotenv import dotenv_values

KEY_NAMES = {
    "JOOBLE_API_KEY",
    "JOOBLE_INDIA_API_KEY",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "NVIDIA_API_KEY",
    "ADZUNA_APP_ID",
    "ADZUNA_APP_KEY",
}


@lru_cache(maxsize=1)
def git_executable() -> str:
    """Find Git even when a developer shell does not add its executable to PATH."""
    configured = os.getenv("GIT_EXECUTABLE")
    candidates = [configured, shutil.which("git"), shutil.which("git.exe")]
    roots = (
        os.getenv("ProgramFiles", r"C:\Program Files"),
        os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    )
    for root in roots:
        base = Path(root)
        candidates.extend(
            [
                str(base / "Git" / "cmd" / "git.exe"),
                str(base / "Git" / "bin" / "git.exe"),
            ]
        )
        visual_studio = base / "Microsoft Visual Studio"
        if visual_studio.is_dir():
            candidates.extend(
                str(path) for path in visual_studio.glob("**/Team Explorer/Git/cmd/git.exe")
            )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise FileNotFoundError("Git executable not found.")


def configured_secrets(root: Path) -> set[bytes]:
    """Read configured credentials for matching only; never print or persist them."""
    values = dotenv_values(root / ".env", interpolate=False)
    secrets = set()
    for name, value in values.items():
        if name in KEY_NAMES and value:
            secrets.add(value.encode())
            secrets.add(quote(value, safe="").encode())
    return secrets


def check(root: Path) -> bool:
    """Scan Git's file list, including untracked files, without echoing matching contents."""
    secrets = configured_secrets(root)
    if not secrets:
        return True
    git = git_executable()
    # A cleaned-up working copy can still have the secret staged. Pass values via stdin
    # so they never appear in the process command line or a temporary pattern file.
    staged = subprocess.run(
        [git, "grep", "--cached", "-q", "-F", "-f", "-"],
        cwd=root,
        input=b"\n".join(sorted(secrets)) + b"\n",
        stderr=subprocess.DEVNULL,
    )
    if staged.returncode == 0:
        return False
    if staged.returncode != 1:
        raise OSError("Cannot scan the Git index")
    paths = subprocess.check_output(
        [git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root
    )
    for raw in paths.split(b"\0"):
        if not raw:
            continue
        path = root / os.fsdecode(raw)
        # Git records the target name of a symlink, not the contents of its destination.
        if path.is_symlink():
            data = os.fsencode(os.readlink(path))
        elif path.is_file():
            data = path.read_bytes()
        else:
            continue
        if any(secret in raw or secret in data for secret in secrets):
            return False
    return True


def check_history(root: Path) -> bool:
    """Search commit diffs for current configured credentials without displaying patches."""
    secrets = configured_secrets(root)
    if not secrets:
        return True
    history = subprocess.check_output(
        [git_executable(), "log", "--all", "--patch", "--binary", "--no-ext-diff", "--format="],
        cwd=root,
    )
    return not any(secret in history for secret in secrets)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--history", action="store_true", help="also scan all reachable Git commit patches"
    )
    args = parser.parse_args()
    try:
        root = Path(__file__).resolve().parents[1]
        clean = check(root) and (not args.history or check_history(root))
    except (OSError, subprocess.SubprocessError):
        sys.exit("Secret check could not read the repository.")
    if not clean:
        sys.exit("A configured provider credential appears in a file eligible for commit.")
    print("Secret check passed.")
