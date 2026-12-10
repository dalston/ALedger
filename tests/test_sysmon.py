"""Tests for hl.hl_ai_sysmon — system monitor module."""
from __future__ import annotations

import textwrap
from unittest import mock

import pytest

from hl.hl_ai_sysmon import SysMonitor, format_uptime


# ── Helpers ───────────────────────────────────────────────────────────


def _make_monitor(**overrides) -> SysMonitor:
    """Create a SysMonitor with /proc reads mocked out."""
    with mock.patch.object(SysMonitor, "_read_cpu_raw", return_value=[]):
        with mock.patch.object(SysMonitor, "_read_disk_raw", return_value={}):
            with mock.patch.object(SysMonitor, "_read_net_raw", return_value=(0, 0)):
                mon = SysMonitor()
    for k, v in overrides.items():
        setattr(mon, k, v)
    return mon


SAMPLE_DISKSTATS = textwrap.dedent("""\
       8       0 sda 1000 0 20000 0 500 0 10000 0 0 0 0 0 0 0 0 0 0
       8       1 sda1 800 0 16000 0 400 0 8000 0 0 0 0 0 0 0 0 0 0
     259       0 nvme0n1 2000 0 40000 0 1000 0 20000 0 0 0 0 0 0 0 0 0 0
     259       1 nvme0n1p1 1500 0 30000 0 800 0 16000 0 0 0 0 0 0 0 0 0 0
       7       0 loop0 100 0 200 0 0 0 0 0 0 0 0 0 0 0 0 0 0
""")

SAMPLE_NET_DEV = textwrap.dedent("""\
    Inter-|   Receive                                                |  Transmit
     face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
        lo: 1000000   5000    0    0    0     0          0         0  1000000   5000    0    0    0     0       0          0
      eth0: 2048000  10000    0    0    0     0          0         0  1024000   8000    0    0    0     0       0          0
     wlan0:  512000   3000    0    0    0     0          0         0   256000   2000    0    0    0     0       0          0
""")

SAMPLE_OLLAMA_PS = textwrap.dedent("""\
    NAME                 ID              SIZE     PROCESSOR    CONTEXT    UNTIL              
    qwen3:8b             abc123def456    8 GB     100% GPU     4096       4 minutes from now    
""")

SAMPLE_OLLAMA_PS_CPU = textwrap.dedent("""\
    NAME                 ID              SIZE     PROCESSOR    CONTEXT    UNTIL              
    llama3:7b            xyz789abc012    14 GB    100% CPU     2048       3 minutes from now    
""")

SAMPLE_OLLAMA_PS_MULTI = textwrap.dedent("""\
    NAME                 ID              SIZE     PROCESSOR    CONTEXT    UNTIL              
    qwen3:8b             abc123def456    8 GB     100% GPU     4096       4 minutes from now    
    llama3:7b            xyz789abc012    14 GB    100% CPU     2048       3 minutes from now    
""")

SAMPLE_OLLAMA_PS_EMPTY = "NAME                 ID              SIZE     PROCESSOR    CONTEXT    UNTIL\n"


# ── format_uptime ─────────────────────────────────────────────────────


class TestFormatUptime:
    def test_hours(self):
        assert format_uptime(3661) == "01:01:01"

    def test_days(self):
        assert format_uptime(90061) == "1d 01:01"

    def test_zero(self):
        assert format_uptime(0) == "00:00:00"


# ── _empty ────────────────────────────────────────────────────────────


class TestEmpty:
    def test_has_new_keys(self):
        mon = _make_monitor()
        e = mon._empty()
        assert e["disk_read_kb"] == 0.0
        assert e["disk_write_kb"] == 0.0
        assert e["net_rx_kb"] == 0.0
        assert e["net_tx_kb"] == 0.0
        assert e["ollama_models"] == []

    def test_has_old_keys(self):
        mon = _make_monitor()
        e = mon._empty()
        assert "cpu_pcts" in e
        assert "mem_total" in e
        assert "load_1" in e
        assert "uptime" in e


# ── _read_disk_raw ────────────────────────────────────────────────────


class TestReadDiskRaw:
    def test_parses_whole_disks(self):
        mon = _make_monitor()
        m = mock.mock_open(read_data=SAMPLE_DISKSTATS)
        with mock.patch("builtins.open", m):
            result = mon._read_disk_raw()
        assert "sda" in result
        assert "nvme0n1" in result
        assert "sda1" not in result
        assert "nvme0n1p1" not in result
        assert "loop0" not in result

    def test_sector_values(self):
        mon = _make_monitor()
        m = mock.mock_open(read_data=SAMPLE_DISKSTATS)
        with mock.patch("builtins.open", m):
            result = mon._read_disk_raw()
        assert result["sda"] == (20000, 10000)
        assert result["nvme0n1"] == (40000, 20000)

    def test_os_error(self):
        mon = _make_monitor()
        with mock.patch("builtins.open", side_effect=OSError):
            result = mon._read_disk_raw()
        assert result == {}


# ── _read_disk_rate ───────────────────────────────────────────────────


class TestReadDiskRate:
    def test_calculates_rate(self):
        mon = _make_monitor()
        mon._prev_disk = {"sda": (10000, 5000)}
        m = mock.mock_open(read_data=textwrap.dedent("""\
               8       0 sda 0 0 20000 0 0 0 15000 0 0 0 0 0 0 0 0 0 0
        """))
        with mock.patch("builtins.open", m):
            result = mon._read_disk_rate(1.0)
        assert result["disk_read_kb"] == round(10000 * 512 / 1024.0, 1)
        assert result["disk_write_kb"] == round(10000 * 512 / 1024.0, 1)

    def test_no_previous(self):
        mon = _make_monitor()
        mon._prev_disk = {}
        m = mock.mock_open(read_data=textwrap.dedent("""\
               8       0 sda 0 0 20000 0 0 0 15000 0 0 0 0 0 0 0 0 0 0
        """))
        with mock.patch("builtins.open", m):
            result = mon._read_disk_rate(1.0)
        assert result["disk_read_kb"] == 0.0
        assert result["disk_write_kb"] == 0.0


# ── _read_net_raw ─────────────────────────────────────────────────────


class TestReadNetRaw:
    def test_parses_interfaces(self):
        mon = _make_monitor()
        m = mock.mock_open(read_data=SAMPLE_NET_DEV)
        with mock.patch("builtins.open", m):
            rx, tx = mon._read_net_raw()
        assert rx == 2048000 + 512000
        assert tx == 1024000 + 256000

    def test_excludes_loopback(self):
        mon = _make_monitor()
        m = mock.mock_open(read_data=SAMPLE_NET_DEV)
        with mock.patch("builtins.open", m):
            rx, tx = mon._read_net_raw()
        assert rx < 1000000 + 2048000 + 512000

    def test_os_error(self):
        mon = _make_monitor()
        with mock.patch("builtins.open", side_effect=OSError):
            rx, tx = mon._read_net_raw()
        assert rx == 0
        assert tx == 0


# ── _read_net_rate ────────────────────────────────────────────────────


class TestReadNetRate:
    def test_calculates_rate(self):
        mon = _make_monitor()
        mon._prev_net = (1000000, 500000)
        m = mock.mock_open(read_data=SAMPLE_NET_DEV)
        with mock.patch("builtins.open", m):
            result = mon._read_net_rate(1.0)
        expected_rx = round((2048000 + 512000 - 1000000) / 1024.0, 1)
        expected_tx = round((1024000 + 256000 - 500000) / 1024.0, 1)
        assert result["net_rx_kb"] == expected_rx
        assert result["net_tx_kb"] == expected_tx


# ── _read_ollama ──────────────────────────────────────────────────────


class TestReadOllama:
    def test_parses_gpu_model(self):
        mon = _make_monitor()
        proc = mock.Mock(returncode=0, stdout=SAMPLE_OLLAMA_PS)
        with mock.patch("subprocess.run", return_value=proc):
            models = mon._read_ollama()
        assert len(models) == 1
        assert models[0]["name"] == "qwen3:8b"
        assert models[0]["size_gb"] == 8.0
        assert models[0]["vram_pct"] == 100.0
        assert "minutes" in models[0]["until"]

    def test_parses_cpu_model(self):
        mon = _make_monitor()
        proc = mock.Mock(returncode=0, stdout=SAMPLE_OLLAMA_PS_CPU)
        with mock.patch("subprocess.run", return_value=proc):
            models = mon._read_ollama()
        assert len(models) == 1
        assert models[0]["vram_pct"] == 0.0
        assert models[0]["size_gb"] == 14.0

    def test_parses_multiple_models(self):
        mon = _make_monitor()
        proc = mock.Mock(returncode=0, stdout=SAMPLE_OLLAMA_PS_MULTI)
        with mock.patch("subprocess.run", return_value=proc):
            models = mon._read_ollama()
        assert len(models) == 2
        assert models[0]["vram_pct"] == 100.0
        assert models[1]["vram_pct"] == 0.0

    def test_empty_output(self):
        mon = _make_monitor()
        proc = mock.Mock(returncode=0, stdout=SAMPLE_OLLAMA_PS_EMPTY)
        with mock.patch("subprocess.run", return_value=proc):
            models = mon._read_ollama()
        assert models == []

    def test_command_not_found(self):
        mon = _make_monitor()
        with mock.patch("subprocess.run", side_effect=OSError):
            models = mon._read_ollama()
        assert models == []

    def test_timeout(self):
        import subprocess
        mon = _make_monitor()
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("ollama", 3)):
            models = mon._read_ollama()
        assert models == []

    def test_caching(self):
        mon = _make_monitor()
        proc = mock.Mock(returncode=0, stdout=SAMPLE_OLLAMA_PS)
        with mock.patch("subprocess.run", return_value=proc) as run_mock:
            mon._read_ollama()
            mon._read_ollama()
        assert run_mock.call_count == 1


# ── snapshot integration ──────────────────────────────────────────────


class TestSnapshotNewKeys:
    def test_non_available_has_new_keys(self):
        with mock.patch("hl.hl_ai_sysmon.AVAILABLE", False):
            mon = _make_monitor()
            s = mon.snapshot()
        assert "disk_read_kb" in s
        assert "net_rx_kb" in s
        assert "ollama_models" in s
