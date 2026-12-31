"""Demo organization: always provided, resettable, synthetic
Dallas family-of-5 dataset, real orgs untouched."""
from datetime import date
from pathlib import Path

from aledger.journal import parse_file
from aledger.services.demo import ensure_demo, reset_demo
from aledger.services.demo_data import demo_files, month_range

END = date(2026, 12, 30)


def test_dataset_contents():
    files = demo_files(END)
    journal = files["journal/main.journal"]
    assert "Family of 5" in journal and "Dallas, TX" in journal
    assert "expenses:housing:mortgage" in journal
    assert "$2,000.00" in journal
    assert "expenses:auto:fuel:van" in journal
    assert "expenses:auto:fuel:car" in journal
    assert "expenses:kids:childcare" in journal
    assert "CITY OF DALLAS WATER" in journal
    assert "journal/budget.journal" in files
    assert "rules/prosperity.rules" in files
    csvs = [k for k in files if k.startswith("import/")]
    assert len(csvs) == 6
    # Rolling 6 months ending current month.
    assert month_range(END)[0] == (2026, 7)
    assert "2026-07-01" in journal and "2026-12-" in journal
    # Deterministic.
    assert demo_files(END) == files


def test_provision_reset_idempotent_real_org_safe(
        tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    real = tmp_path / "organizations/real-org/journal"
    real.mkdir(parents=True)
    (real / "main.journal").write_text(
        "2026-01-01 * Real\n"
        "    assets:bank:checking  $1.00\n"
        "    income:salary  $-1.00\n")
    first = ensure_demo(tmp_path, end=END)
    assert first["created"] is True
    assert first["transactions"] > 100
    demo_journal = (tmp_path / "organizations/demo/journal"
                    / "main.journal")
    original = demo_journal.read_bytes()
    txns = parse_file(demo_journal)
    assert len(txns) == first["transactions"]
    # Mutate Demo, then reset: back to example, prior trashed.
    demo_journal.write_text(demo_journal.read_text()
                            + "\n2026-12-31 * Demo edit\n"
                            "    assets:cash  $5.00\n"
                            "    income:salary  $-5.00\n")
    result = reset_demo(tmp_path, end=END)
    assert result["reset"] is True and result["trashed_to"]
    assert Path(result["trashed_to"]).is_dir()
    assert demo_journal.read_bytes() == original
    # Idempotent: reset again, same bytes.
    reset_demo(tmp_path, end=END)
    assert demo_journal.read_bytes() == original
    # Real org untouched throughout.
    assert "Real" in (real / "main.journal").read_text()
    # ensure never overwrites existing Demo.
    demo_journal.write_text(demo_journal.read_text() + "\n")
    assert ensure_demo(tmp_path, end=END)["created"] is False


def test_owner_grant_and_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config/users.yaml").write_text(
        "users:\n  david:\n    organizations:\n"
        "      organization-1: owner\n")
    ensure_demo(tmp_path, end=END)
    users = (tmp_path / "config/users.yaml").read_text()
    assert "demo: owner" in users
    meta = (tmp_path / "organizations/demo/config/metadata.yaml")
    assert "name: Demo" in meta.read_text()


def test_cli_reset_requires_yes(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    from aledger.demo_cmd import main
    assert main(["reset"]) == 2  # non-tty, no --yes
    assert main(["reset", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "Demo organization reset" in out
    assert (tmp_path / "organizations/demo/journal"
            / "main.journal").is_file()


def test_web_reset_route_confirm_and_acl(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_demo(tmp_path, end=END)
    from urllib.parse import urlparse
    from aledger.web.demo_routes import handle_demo

    class Handler:
        command = "POST"
        headers = {"X-User": "view"}
        body = {"confirm": True}

        def _check_token(self):
            return True

        def _read_json(self):
            return self.body, None

        def _require(self, user, org, level):
            if user != "ed":
                raise PermissionError("viewer")

        def _json(self, status, payload):
            self.status, self.payload = status, payload

        def _error_response(self, exc):
            self.status = 500

    h = Handler()
    handle_demo(h, urlparse("/api/demo/reset"),
                lambda qs, headers, data: "demo")
    assert h.status == 403  # viewer cannot reset
    h.headers = {"X-User": "ed"}
    h.body = {}
    handle_demo(h, urlparse("/api/demo/reset"),
                lambda qs, headers, data: "demo")
    assert h.status == 400  # confirmation required
    h.body = {"confirm": True}
    handle_demo(h, urlparse("/api/demo/reset"),
                lambda qs, headers, data: "demo")
    assert h.status == 200 and h.payload["reset"] is True
