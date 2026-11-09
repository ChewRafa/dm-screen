"""Guard against committing downloaded game data or user uploads.

5e.tools data and uploaded maps are copyrighted third-party content. They must
stay in gitignored runtime directories.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def git_tracked_files() -> list[str]:
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return result.stdout.splitlines()


def test_no_reference_data_or_uploads_tracked() -> None:
    tracked = git_tracked_files()
    forbidden = [
        path
        for path in tracked
        if path.startswith("data/")
        or path == "campaign.db"
        or (path.startswith("static/uploads/") and path != "static/uploads/.gitkeep")
    ]
    assert not forbidden, f"copyrighted data/uploads are tracked: {forbidden}"


def test_runtime_paths_are_ignored() -> None:
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/" in ignore
    assert "*.db" in ignore
    assert "static/uploads/*" in ignore
