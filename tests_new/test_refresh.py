"""refresh.sh: ssh-agent/key, git pull, container down, then rest."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REFRESH = (REPO / "bin" / "refresh.sh").read_text()


def test_ssh_agent_started_only_when_inaccessible():
    assert ". <(ssh-agent)" in REFRESH
    assert 'rc=0' in REFRESH and 'ssh-add -l' in REFRESH


def test_ssh_add_only_when_fingerprint_missing():
    assert "SHA256:uTb6p6ANbEQsdCIzAAcUuNdd3JryAk86PDhkSy2ZKJQ" in REFRESH
    assert 'grep -Fq "$SSH_KEY_FINGERPRINT"' in REFRESH


def test_git_pull_before_tests_and_dirty_tree_protected():
    assert REFRESH.index("git pull --ff-only") < REFRESH.index("1/4 tests")
    assert "git status --porcelain" in REFRESH


def test_running_container_taken_down_before_build():
    assert "docker compose down aledger" in REFRESH
    assert REFRESH.index("take_container_down") < REFRESH.index(
        "docker build -t aledger:latest")


def test_escape_hatches_and_diagnose_skips():
    for flag in ("--no-ssh", "--no-pull", "--diagnose"):
        assert flag in REFRESH
    # diagnose exits before ssh/pull run
    assert REFRESH.index('if [ "$DIAGNOSE" = 1 ]') < REFRESH.index(
        "ensure_ssh\n")
