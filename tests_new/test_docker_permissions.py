"""Bind-mount permissions: container writes as the host user.

Regression: compose used ${UID}/${GID} — UID is an unexported bash
builtin, GID is not a bash variable — so compose always defaulted
to 1000:1000, the entrypoint chowned ~/.aledger to 1000:1000, and
the host user then got Permission denied on `init --example`.
"""
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_compose_does_not_use_unexported_uid_gid():
    compose = (REPO / "docker-compose.yml").read_text()
    assert "ALEDGER_UID: ${UID" not in compose
    assert "ALEDGER_GID: ${GID" not in compose
    assert "ALEDGER_UID: ${ALEDGER_UID:-}" in compose
    assert "ALEDGER_GID: ${ALEDGER_GID:-}" in compose


def test_entrypoint_infers_owner_from_bind_mount():
    entry = (REPO / "docker" / "entrypoint.sh").read_text()
    assert "stat -c '%u'" in entry
    assert "stat -c '%g'" in entry
    # Fixes mixed ownership, not a blind recursive steal.
    assert "! -uid" in entry


def test_refresh_and_docker_wrapper_pass_real_uid_gid():
    refresh = (REPO / "bin" / "refresh.sh").read_text()
    assert 'export ALEDGER_UID="$(id -u)"' in refresh
    assert 'ALEDGER_GID="$(id -g)"' in refresh
    wrapper = (REPO / "bin" / "aledger").read_text()
    assert 'ALEDGER_UID="$(id -u)"' in wrapper
    assert 'ALEDGER_GID="$(id -g)"' in wrapper
