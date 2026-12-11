"""test_ops — git helpers, backup/restore, completions, workflow
(allowlist + shell-injection rejection), templates. Synthetic
data only; git tests use the real git binary in tmp dirs."""
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path

import pytest

from aledger.core.errors import AledgerError
from aledger.core.paths import ensure_organization, journal_file
from aledger.ops import backup as backup_mod
from aledger.ops import completions, gitops, templates, workflow
from aledger.ops.cli import main as ops_main

ORG = "organization-1"
JOURNAL = """\
2026-01-01 Opening balances
    assets:bank:checking  $1,000.00
    equity:opening-balances  $-1,000.00
"""


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL, encoding="utf-8")
    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "config" / ".web-token").write_text(
        "SECRET-TOKEN", encoding="utf-8")
    return tmp_path


def _git(root, *argv):
    return subprocess.run(["git", "-C", str(root), *argv],
                          capture_output=True, text=True, check=True)


# -- git ----------------------------------------------------------------

def test_git_init_status_commit_log(data):
    assert gitops.git_init()["initialized"] is True
    assert gitops.git_init()["already_repo"] is True
    status = gitops.git_status()
    assert status["untracked"] >= 1 and not status["clean"]
    result = gitops.git_commit()
    assert result["committed"] and result["files"] >= 2
    # default message: timestamp + count, no financial data
    assert result["message"].startswith("aledger data ")
    assert "Opening" not in result["message"]
    assert "1000" not in result["message"]
    tracked = _git(data, "ls-files").stdout
    assert ".web-token" not in tracked
    assert "SECRET-TOKEN" not in _git(
        data, "log", "-p").stdout
    assert gitops.git_status()["clean"] is True
    assert gitops.git_commit()["committed"] is False
    log = gitops.git_log()
    assert len(log["commits"]) == 1
    # a tracked-then-modified journal commits under a custom message
    journal_file(ORG).write_text(JOURNAL + "\n; note\n")
    assert gitops.git_commit("manual note")["committed"] is True
    assert "manual note" in gitops.git_log()["commits"][0]


def test_git_org_dir_and_missing_git(data, monkeypatch):
    org_root = data / "organizations" / ORG
    assert gitops.git_init(ORG)["path"] == str(org_root)
    assert gitops.git_commit(organization=ORG)["committed"] is True
    monkeypatch.setattr(gitops.shutil, "which", lambda _: None)
    with pytest.raises(AledgerError) as exc:
        gitops.git_status()
    assert exc.value.code == "io-error"
    assert "git" in exc.value.message


def test_git_status_without_repo_is_coded(data):
    with pytest.raises(AledgerError):
        gitops.git_status()


# -- backup / restore -----------------------------------------------------

def _archive_names(path):
    with tarfile.open(path, "r:gz") as tar:
        return tar.getnames()


def test_backup_restore_roundtrip(data, tmp_path):
    out = tmp_path / "out" / "backup.tar.gz"
    result = backup_mod.create_backup(out)
    assert result["excluded_token_files"] == 1
    names = _archive_names(out)
    assert backup_mod.MANIFEST_NAME in names
    assert not any(n.endswith(".web-token") for n in names)
    assert backup_mod.verify_backup(out)["files"] == result["files"]
    # manifest hashes match the journal bytes
    with tarfile.open(out, "r:gz") as tar:
        manifest = json.loads(tar.extractfile(
            backup_mod.MANIFEST_NAME).read())
    rel = f"organizations/{ORG}/journal/main.journal"
    assert manifest["files"][rel]["sha256"] == hashlib.sha256(
        JOURNAL.encode()).hexdigest()
    # mutate + delete + rotate token, then restore
    journal_file(ORG).write_text("garbage\n")
    (data / "config" / ".web-token").write_text("NEW-TOKEN")
    restored = backup_mod.restore_backup(out)
    assert journal_file(ORG).read_text() == JOURNAL
    assert (data / "config" / ".web-token").read_text() == "NEW-TOKEN"
    assert restored["token_preserved"] is True
    pre = Path(restored["pre_restore_backup"])
    assert pre.is_file() and "pre-restore" in pre.name


def _craft_tar(path, members):
    """members: {name: bytes | ('symlink', target)}"""
    with tarfile.open(path, "w:gz") as tar:
        for name, payload in members.items():
            if isinstance(payload, tuple):
                info = tarfile.TarInfo(name)
                info.type = tarfile.SYMTYPE
                info.linkname = payload[1]
                tar.addfile(info)
            else:
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))


@pytest.mark.parametrize("evil", [
    "../evil.txt", "organizations/../../evil.txt",
    "/tmp/evil.txt", "..\\evil.txt", "a/../../evil.txt",
])
def test_restore_rejects_path_traversal(data, tmp_path, evil):
    archive = tmp_path / "evil.tar.gz"
    manifest = json.dumps({"format": 1, "files": {}}).encode()
    _craft_tar(archive, {evil: b"pwned",
                         backup_mod.MANIFEST_NAME: manifest})
    with pytest.raises(AledgerError):
        backup_mod.restore_backup(archive)
    assert not (tmp_path.parent / "evil.txt").exists()
    assert journal_file(ORG).read_text() == JOURNAL  # untouched


def test_restore_rejects_symlink_and_tamper(data, tmp_path):
    manifest = json.dumps({"format": 1, "files": {}}).encode()
    archive = tmp_path / "link.tar.gz"
    _craft_tar(archive, {"link": ("symlink", "/etc/passwd"),
                         backup_mod.MANIFEST_NAME: manifest})
    with pytest.raises(AledgerError):
        backup_mod.restore_backup(archive)
    # tamper: valid backup, then flip journal bytes, keep manifest
    good = tmp_path / "good.tar.gz"
    backup_mod.create_backup(good)
    with tarfile.open(good, "r:gz") as tar:
        members = {m.name: tar.extractfile(m).read()
                   for m in tar.getmembers() if m.isfile()}
    rel = f"organizations/{ORG}/journal/main.journal"
    forged = bytearray(members[rel])
    forged[0] ^= 0x01  # same size: must fail on hash, not size
    members[rel] = bytes(forged)
    bad = tmp_path / "bad.tar.gz"
    _craft_tar(bad, members)
    with pytest.raises(AledgerError) as exc:
        backup_mod.restore_backup(bad)
    assert "hash mismatch" in exc.value.message
    assert journal_file(ORG).read_text() == JOURNAL


def test_backup_cli_and_restore_requires_yes(data, capsys):
    assert ops_main(["backup", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert Path(out["path"]).is_file()
    assert ops_main(["restore", out["path"]]) == 2  # no --yes, no TTY
    assert ops_main(["restore", out["path"], "--yes"]) == 0
    assert "restored" in capsys.readouterr().out


# -- completions ------------------------------------------------------------

def test_completions_list_all_commands():
    for shell in ("bash", "zsh"):
        script = completions.generate(shell)
        for cmd in completions.COMMANDS:
            assert cmd in script, (shell, cmd)
        for flag in ("--organization", "--yes", "--json"):
            assert flag in script
    assert "complete -F _aledger aledger" in \
        completions.generate("bash")
    assert completions.generate("zsh").startswith("#compdef aledger")
    with pytest.raises(AledgerError):
        completions.generate("fish")


# -- workflow ---------------------------------------------------------------

@pytest.mark.parametrize("step", [
    "check; rm -rf /", "check && id", "check | tee /tmp/x",
    "$(id)", "check `id`", "rm -rf /", "web --port 9999",
    "entry add --yes", "git commit", "restore x.tar.gz --yes",
    "check --organization ../etc", "check --bogus",
    "backup --out x;id", "backup --out ../../etc/passwd",
    "report --month 2026-13", "forecast --months 0",
    "categorize", "", "check > /tmp/x",
])
def test_workflow_rejects_shell_injection(data, step):
    with pytest.raises(AledgerError):
        workflow.add_workflow("evil", [step])
    assert workflow.list_workflows() == []  # nothing stored


def test_workflow_add_list_run_schedule(data, tmp_path, capsys):
    out = tmp_path / "wf-backup.tar.gz"
    workflow.add_workflow("nightly", [
        f"check --organization {ORG}",
        f"backup --out {out}",
        "categorize WALMART SUPERCENTER",
    ])
    rows = workflow.list_workflows()
    assert rows[0]["name"] == "nightly"
    assert rows[0]["steps"][0] == ["check", "--organization", ORG]
    with pytest.raises(AledgerError):
        workflow.add_workflow("nightly", ["check"])  # duplicate
    result = workflow.run_workflow("nightly")
    assert result["exit_code"] == 0, result
    assert out.is_file()  # backup step really ran
    capsys.readouterr()
    sched = workflow.schedule_workflow("nightly", "06:30")
    assert Path(sched["timer"]).is_file()
    timer = Path(sched["timer"]).read_text()
    assert "OnCalendar=*-*-* 06:30:00" in timer
    assert "workflow run nightly" in Path(
        sched["service"]).read_text()
    assert sched["cron"].startswith("30 6 * * *")
    assert any("Nothing was enabled" in ln
               for ln in sched["instructions"])
    with pytest.raises(AledgerError):
        workflow.schedule_workflow("nightly", "25:99")
    with pytest.raises(AledgerError):
        workflow.run_workflow("nope")


def test_workflow_run_revalidates_store(data):
    # hand-edited store cannot smuggle a non-allowlisted step
    path = workflow.workflows_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"workflows": {
        "smuggled": {"steps": [["web", "--port", "9999"]]}}}))
    with pytest.raises(AledgerError):
        workflow.run_workflow("smuggled")
    path.write_text(json.dumps({"workflows": {
        "smuggled": {"steps": [["check;id"]]}}}))
    with pytest.raises(AledgerError):
        workflow.run_workflow("smuggled")


def test_workflow_cli(data, capsys):
    assert ops_main(["workflow", "add", "quick",
                     "--step", "check",
                     "--step", "status"]) == 0
    assert ops_main(["workflow", "list"]) == 0
    out = capsys.readouterr().out
    assert "quick" in out and "check" in out
    assert ops_main(["workflow", "add", "bad",
                     "--step", "check; id"]) == 2


# -- templates --------------------------------------------------------------

def test_template_add_list_apply_delete(data, capsys):
    templates.add_template(
        ORG, "rent", description="Rent", account="expenses:housing",
        amount="1500.00", tags=["fixed"])
    rows = templates.list_templates(ORG)
    assert rows[0]["name"] == "rent"
    assert rows[0]["amount"] == "1500.00"
    with pytest.raises(AledgerError):
        templates.add_template(ORG, "rent", description="Rent",
                               account="expenses:housing",
                               amount="1")
    with pytest.raises(AledgerError):
        templates.add_template(ORG, "bad", description="x;y",
                               account="expenses:housing",
                               amount="1")
    # apply via CLI needs --yes non-TTY
    assert ops_main(["template", "apply", "rent",
                     "--organization", ORG,
                     "--date", "2026-02-01"]) == 2
    assert ops_main(["template", "apply", "rent",
                     "--organization", ORG, "--date", "2026-02-01",
                     "--yes"]) == 0
    text = journal_file(ORG).read_text()
    assert "2026-02-01 Rent" in text and "expenses:housing" in text
    assert ops_main(["template", "list",
                     "--organization", ORG]) == 0
    assert "rent" in capsys.readouterr().out
    assert templates.delete_template(ORG, "rent")["deleted"]
    with pytest.raises(AledgerError):
        templates.apply_template(ORG, "rent")


def test_ops_cli_git_and_completions(data, capsys):
    assert ops_main(["git", "init"]) == 0
    assert ops_main(["git", "commit"]) == 0
    assert ops_main(["git", "status", "--json"]) == 0
    out = capsys.readouterr().out
    assert '"clean": true' in out
    assert ops_main(["completions", "bash"]) == 0
    assert "workflow" in capsys.readouterr().out
    assert ops_main(["git", "log", "--limit", "5"]) == 0
