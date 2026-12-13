"""Check files eligible for commit against the actual local provider credentials."""

import os
import subprocess
import sys
from pathlib import Path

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


def check(root: Path) -> bool:
    """Scan Git's file list, including untracked files, without echoing matching contents."""
    values = dotenv_values(root / ".env", interpolate=False)
    secrets = [v.encode() for name, v in values.items() if name in KEY_NAMES and v]
    if not secrets:
        return True
    # A cleaned-up working copy can still have the secret staged. Pass values via stdin
    # so they never appear in the process command line or a temporary pattern file.
    staged = subprocess.run(
        ["git", "grep", "--cached", "-q", "-F", "-f", "-"],
        cwd=root,
        input=b"\n".join(secrets) + b"\n",
        stderr=subprocess.DEVNULL,
    )
    if staged.returncode == 0:
        return False
    if staged.returncode != 1:
        raise OSError("Cannot scan the Git index")
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root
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


if __name__ == "__main__":
    try:
        clean = check(Path(__file__).resolve().parents[1])
    except (OSError, subprocess.SubprocessError):
        sys.exit("Secret check could not read the repository.")
    if not clean:
        sys.exit("A configured provider credential appears in a file eligible for commit.")
    print("Secret check passed.")
