"""Exercise generic data-commit publication against a real local Git remote."""

import os
import subprocess
import tempfile
import time
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
PUBLISH_SCRIPT = ROOT / "scripts" / "push_data_commit.sh"


def git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def test_shallow_clone_retries_transient_error_and_preserves_concurrent_commits() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        remote = root / "remote.git"
        seed = root / "seed"
        bot = root / "bot"
        live = root / "live"
        verification = root / "verification"

        git("init", "--bare", str(remote), cwd=root)
        git("clone", str(remote), str(seed), cwd=root)
        git("config", "user.name", "Test Bot", cwd=seed)
        git("config", "user.email", "test@example.com", cwd=seed)
        (seed / "site" / "data").mkdir(parents=True)
        (seed / "site" / "data" / "traffic-safety.json").write_text("old safety\n")
        (seed / "site" / "data" / "live-transit.json").write_text("old live\n")
        git("add", ".", cwd=seed)
        git("commit", "-m", "initial", cwd=seed)
        git("branch", "-M", "main", cwd=seed)
        git("push", "origin", "main", cwd=seed)

        for index in range(3):
            (seed / "site" / "data" / "live-transit.json").write_text(f"live {index}\n")
            git("add", "site/data/live-transit.json", cwd=seed)
            git("commit", "-m", f"live {index}", cwd=seed)
        git("push", "origin", "main", cwd=seed)

        remote_url = f"file://{remote}"
        for checkout in (bot, live):
            git("clone", "--depth=20", "--branch", "main", remote_url, str(checkout), cwd=root)
            git("config", "user.name", "Test Bot", cwd=checkout)
            git("config", "user.email", "test@example.com", cwd=checkout)

        (bot / "site" / "data" / "traffic-safety.json").write_text("new safety\n")
        git("add", "site/data/traffic-safety.json", cwd=bot)
        git("commit", "-m", "data: update traffic safety history", cwd=bot)

        (live / "site" / "data" / "live-transit.json").write_text("newer live\n")
        git("add", "site/data/live-transit.json", cwd=live)
        git("commit", "-m", "data: refresh public transit snapshot", cwd=live)
        git("push", "origin", "HEAD:main", cwd=live)

        hook = remote / "hooks" / "pre-receive"
        hook.write_text(
            "#!/bin/sh\n"
            "if [ ! -f ./rejected-once ]; then\n"
            "  touch ./rejected-once\n"
            "  echo 'Internal Server Error' >&2\n"
            "  exit 1\n"
            "fi\n"
        )
        hook.chmod(0o755)

        start = time.monotonic()
        result = subprocess.run(["bash", str(PUBLISH_SCRIPT)], cwd=bot, capture_output=True, text=True)
        elapsed = time.monotonic() - start
        assert result.returncode == 0, result.stdout + result.stderr
        assert elapsed >= 4.5, "A temporary GitHub failure must not be retried immediately."

        git("clone", "--branch", "main", remote_url, str(verification), cwd=root)
        assert (verification / "site" / "data" / "traffic-safety.json").read_text() == "new safety\n"
        assert (verification / "site" / "data" / "live-transit.json").read_text() == "newer live\n"


@pytest.mark.parametrize(
    ("rejection", "expected_exit", "expected_pushes"),
    [
        ("remote: Permission denied to github-actions[bot].\nfatal: The requested URL returned error: 403", 1, 1),
        ("! [rejected] HEAD -> main (non-fast-forward)", 1, 5),
    ],
)
def test_data_publication_fails_fast_on_403_and_retries_non_fast_forward(
    tmp_path: Path, rejection: str, expected_exit: int, expected_pushes: int
) -> None:
    binaries = tmp_path / "bin"
    binaries.mkdir()
    commands = {
        "git": """#!/bin/sh
if [ "$1" = push ]; then
  echo push >> "$CALLS"
  printf '%s\n' "$REJECTION" >&2
  exit 1
fi
""",
        "sleep": "#!/bin/sh\nexit 0\n",
    }
    for name, script in commands.items():
        executable = binaries / name
        executable.write_text(script)
        executable.chmod(0o755)
    calls = tmp_path / "calls"
    result = subprocess.run(
        ["bash", str(PUBLISH_SCRIPT)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": f"{binaries}:{os.environ['PATH']}",
            "CALLS": str(calls),
            "REJECTION": rejection,
        },
    )
    assert result.returncode == expected_exit, result.stderr
    assert calls.read_text().splitlines() == ["push"] * expected_pushes
    assert result.stderr.count(rejection.splitlines()[0]) == 1
