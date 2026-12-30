"""Dashboard period comparisons + row AI-button removal +
Ollama container detect/health (David Dec 22).

Weekly=days, Monthly=months+weeks, Quarterly=quarters+
months of year, Yearly=years+quarters+months. Ask AI tray
only on transaction rows. Ollama: container endpoint
host.docker.internal, loopback-bind fix named exactly.
"""
import os
import stat
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

from aledger.journal import parse_journal
from aledger.services.ollama_health import ollama_health
from aledger.services.period_compare import comparisons

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "lib/aledger/web/static"

JOURNAL = """
2025-06-10 PAYROLL
    assets:bank:checking  $1000.00
    income:salary  $-1000.00
2026-06-01 PAYROLL
    assets:bank:checking  $1200.00
    income:salary  $-1200.00
2026-06-02 GROCERY
    assets:bank:checking  $-200.00
    expenses:food:grocery  $200.00
2026-06-09 GROCERY
    assets:bank:checking  $-50.00
    expenses:food:grocery  $50.00
2026-06-10 ILS SHOP
    assets:cash:ils  ₪-70.00
    expenses:food:grocery  ₪70.00
"""


def txns():
    return parse_journal(JOURNAL)


def test_weekly_days_delta_and_summary():
    secs = comparisons(txns(), "week", date(2026, 6, 10),
                       today=date(2026, 6, 10))
    assert [s["id"] for s in secs] == ["compare-days"]
    days = secs[0]["buckets"]
    assert len(days) == 7
    assert days[0]["begin"] == date(2026, 6, 8)  # Monday
    wed = days[2]
    assert wed["current"] and wed["partial"]
    assert wed["totals"]["ILS"]["expenses"] == Decimal("70.00")
    assert "USD" not in wed["totals"]  # never summed across
    tue = days[1]
    assert tue["totals"]["USD"]["expenses"] == Decimal("50.00")
    # vs same day last week (Jun 2: $200 expense)
    assert tue["delta"]["USD"]["expenses"] == Decimal("-150.00")
    assert secs[0]["summary"]["label"] == "Week total"
    assert secs[0]["summary"]["delta_label"] == "vs previous week"


def test_monthly_months_and_weeks_yoy():
    secs = comparisons(txns(), "month", date(2026, 6, 10),
                       today=date(2026, 6, 10))
    assert [s["id"] for s in secs] == ["compare-months",
                                       "compare-weeks"]
    months = secs[0]["buckets"]
    assert len(months) == 12
    assert months[-1]["label"] == "June"
    assert months[-1]["numeric_label"] == "2026-06"
    assert months[-1]["current"] and months[-1]["partial"]
    assert months[-1]["totals"]["USD"]["income"] == Decimal("1200")
    # yoy vs 2025-06 income $1000
    assert months[-1]["yoy"]["USD"]["income"] == Decimal("200")
    weeks = secs[1]["buckets"]
    assert all(b["begin"].weekday() == 0 for b in weeks)
    assert all((b["end"] - b["begin"]).days == 6 for b in weeks)
    assert weeks[0]["begin"] <= date(2026, 6, 1) <= weeks[0]["end"]


def test_quarterly_quarters_and_year_months_subtotals():
    secs = comparisons(txns(), "quarter", date(2026, 6, 10),
                       today=date(2026, 6, 10))
    assert [s["id"] for s in secs] == ["compare-quarters",
                                       "compare-months"]
    assert len(secs[0]["buckets"]) == 8
    assert secs[0]["buckets"][-1]["label"] == "Q2"
    assert secs[0]["buckets"][-1]["numeric_label"] == "2026-Q2"
    months = secs[1]["buckets"]
    assert len(months) == 16  # 12 months + 4 subtotals
    subs = [b for b in months if b.get("subtotal")]
    assert [b["label"] for b in subs] == [
        "Q1 total", "Q2 total", "Q3 total", "Q4 total"]


def test_yearly_years_quarters_months():
    secs = comparisons(txns(), "year", date(2026, 6, 10),
                       today=date(2026, 6, 10))
    assert [s["id"] for s in secs] == [
        "compare-years", "compare-quarters",
        "compare-months"]
    assert [b["label"] for b in secs[0]["buckets"]] == [
        "2022", "2023", "2024", "2025", "2026"]
    assert len(secs[1]["buckets"]) == 4
    assert len(secs[2]["buckets"]) == 12
    # All: data spans 2025-06..2026-06, so every unit shows.
    all_secs = comparisons(txns(), "all", date(2026, 6, 10),
                           today=date(2026, 6, 10))
    assert [s["title"] for s in all_secs] == [
        "Years", "Quarters", "Months", "Weeks"]


def test_dashboard_render_per_preset(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    from aledger.core.paths import journal_file
    from aledger.org import create_organization
    from aledger.web.parity_data import build_page_data
    from aledger.web.views import render_view
    create_organization(None, "organization-1", name="One")
    journal_file("organization-1").write_text(JOURNAL)
    for period, title in (("week", "Days"), ("month", "Months"),
                          ("month", "Weeks"),
                          ("quarter", "Quarters"),
                          ("year", "Years"), ("all", "Years")):
        data = build_page_data(
            "organization-1", {"period": period})
        html = render_view(data, "dashboards", can_write=True)
        assert title in html, period
        assert "compare-view-btn" in html
        assert "chart-link compare-bucket" in html
        assert "begin=2026-" in html  # bucket href range


def test_no_ai_button_beside_row_account_fields():
    ai = (STATIC / "ai-suggest.js").read_text()
    assert ".ie-to" not in ai.split("TARGETS")[1].split(";")[0]
    assert "#entry-account" in ai  # Quick Entry keeps it
    uncat = (STATIC / "uncategorized.js").read_text()
    assert "rules-ai-btn" not in uncat
    assert "/api/ai/suggest" not in uncat
    # Kept scopes:
    assert "rules-ai-btn" in (STATIC / "rules.js").read_text()
    assert "AI Suggestion" in (STATIC / "import-ai.js").read_text()
    shell = (REPO / "lib/aledger/web/shell.py").read_text()
    assert "bulk-ai-assign" in shell  # Bulk Edit keeps AI
    tray = (REPO / "lib/aledger/web/txn_actions.py").read_text()
    assert "Ask AI — auto-assign account" in tray


class _Fake:
    def __init__(self, models=None, exc=None):
        self.models, self.exc = models or [], exc

    def list_models(self):
        if self.exc:
            raise self.exc
        return self.models


def _cfg(endpoint="http://host.docker.internal:11434"):
    return {"ollama": {"endpoint": endpoint, "model": "qwen4:latest",
                       "fallback_model": "qwen2.5:3b",
                       "enabled": True}}


def test_ollama_health_verdicts():
    from aledger.ai import OllamaUnreachable
    ok = ollama_health(_cfg(), client=_Fake(["qwen4:latest"]))
    assert ok["code"] == "ok" and ok["reachable"]
    missing = ollama_health(_cfg(), client=_Fake(["qwen2.5:3b"]))
    assert missing["code"] == "ollama-model-missing"
    assert "ollama pull qwen4:latest" in missing["hint"]
    assert "fallback" in missing["message"]
    down = ollama_health(
        _cfg(), client=_Fake(exc=OllamaUnreachable("refused")))
    assert down["code"] == "ollama-unreachable"
    assert "host.docker.internal:11434" in down["message"]
    # Web hint is one line/one command; full detail is doctor's.
    assert "bin/refresh.sh -d" in down["hint"]
    assert "0.0.0.0" not in down["hint"]
    assert "ss -ltnp" in down["detail"]
    assert "OLLAMA_HOST=0.0.0.0:11434" in down["detail"]
    cfg = _cfg(); cfg["ollama"]["enabled"] = False
    assert ollama_health(cfg)["code"] == "ollama-disabled"


def test_compose_ollama_contract():
    compose = (REPO / "docker-compose.yml").read_text()
    assert "host.docker.internal:host-gateway" in compose
    assert "ALEDGER_OLLAMA_HOST" in compose
    assert "host.docker.internal:11434" in compose


def _run_refresh(tmp_path, ss_body, docker_body, env_extra=None):
    stub = tmp_path / "bin"; stub.mkdir(exist_ok=True)
    ip_body = ("#!/usr/bin/env bash\n"
               "echo '2: docker0    inet 127.0.0.1/8 brd "
               "127.255.255.255 scope global docker0'\n")
    for name, body in (("docker", docker_body),
                       ("ss", ss_body),
                       ("ip", ip_body),
                       ("curl", "#!/usr/bin/env bash\nexit 0\n")):
        f = stub / name; f.write_text(body)
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f"{stub}:{os.environ['PATH']}",
               HOME=str(tmp_path),
               ALEDGER_DATA=str(tmp_path / "data"),
               ALEDGER_OLLAMA_PROXY_DIR=str(tmp_path / "cache"))
    for k in ("ALEDGER_OLLAMA_HOST", "OLLAMA_HOST",
              "ALEDGER_INSTALL_EXTRAS", "COMPOSE_FILE"):
        env.pop(k, None)
    env.update(env_extra or {})
    proc = subprocess.run(
        ["bash", "bin/refresh.sh", "--fast", "--no-ssh",
         "--no-pull", "-d", "--no-extras"],
        capture_output=True, text=True, env=env, cwd=REPO,
        timeout=120)
    pidfile = tmp_path / "cache" / "ollama-proxy.pid"
    if pidfile.exists():  # never leak the bridge proxy
        try:
            os.kill(int(pidfile.read_text().strip()), 15)
        except (ValueError, ProcessLookupError, PermissionError):
            pass
    return proc


DOCKER_OK = """#!/usr/bin/env bash
case "$1" in
  exec) echo "MODELS:qwen4:latest,qwen2.5:3b" ;;
  compose) exit 0 ;;
  *) exit 0 ;;
esac
"""


def test_refresh_detect_loopback_bind_and_probe(tmp_path):
    ss = ("#!/usr/bin/env bash\n"
          "echo 'LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:* "
          "users:((\"ollama\",pid=1,fd=3))'\n")
    proc = _run_refresh(tmp_path, ss, DOCKER_OK)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "port 11434" in out
    # Loopback Ollama: bridge proxy auto-started, endpoint :11435.
    assert "loopback-only" in out
    assert "ollama proxy: started pid" in out
    assert "host.docker.internal:11435" in out
    assert "OLLAMA_HOST=0.0.0.0" not in out
    assert ("AI verdict: Ollama reachable from container "
            "via bridge proxy") in out


def test_refresh_detect_env_port(tmp_path):
    ss = "#!/usr/bin/env bash\nexit 0\n"
    proc = _run_refresh(tmp_path, ss, DOCKER_OK,
                        {"OLLAMA_HOST": "0.0.0.0:11500"})
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "port 11500 (OLLAMA_HOST env)" in out
    assert "host.docker.internal:11500" in out


def test_refresh_probe_unreachable_verdict(tmp_path):
    ss = ("#!/usr/bin/env bash\n"
          "echo 'LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:* "
          "users:((\"ollama\",pid=1,fd=3))'\n")
    docker = DOCKER_OK.replace(
        'echo "MODELS:qwen4:latest,qwen2.5:3b"',
        'echo "ERROR:Connection refused"')
    proc = _run_refresh(tmp_path, ss, docker)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out  # AI optional, app runs
    assert "AI verdict: Ollama UNREACHABLE" in out
    assert "next: bin/refresh.sh -d" in out
    assert "rebinds proxy" in out
