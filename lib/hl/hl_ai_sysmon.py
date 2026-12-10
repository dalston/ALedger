"""System monitoring for the AI TUI dashboard.

Reads Linux /proc filesystem to provide CPU, memory, swap, load average,
uptime, disk I/O, and network traffic statistics.  Optionally queries
``ollama ps`` for loaded model information.  Falls back gracefully on
non-Linux platforms or when ollama is not installed.

Usage as library:
    from hl.hl_ai_sysmon import SysMonitor
    mon = SysMonitor()
    stats = mon.snapshot()
"""
from __future__ import annotations

import logging
import os
import subprocess
import time

logger = logging.getLogger(__name__)

__all__ = ["SysMonitor"]

_PROC_STAT = "/proc/stat"
_PROC_MEMINFO = "/proc/meminfo"
_PROC_LOADAVG = "/proc/loadavg"
_PROC_UPTIME = "/proc/uptime"
_PROC_DISKSTATS = "/proc/diskstats"
_PROC_NET_DEV = "/proc/net/dev"

AVAILABLE = os.path.exists(_PROC_STAT)


class SysMonitor:
    """Collects system stats from /proc with 1-second caching."""

    def __init__(self):
        self._prev_cpu: list[tuple[int, int]] = []
        self._prev_time: float = 0.0
        self._cache: dict | None = None
        self._cache_time: float = 0.0
        self._interval: float = 1.0
        self._prev_disk: dict[str, tuple[int, int]] = {}
        self._prev_net: tuple[int, int] = (0, 0)
        self._ollama_cache: list[dict] | None = None
        self._ollama_cache_time: float = 0.0
        self._ollama_interval: float = 5.0
        if AVAILABLE:
            self._prev_cpu = self._read_cpu_raw()
            self._prev_time = time.monotonic()
            self._prev_disk = self._read_disk_raw()
            self._prev_net = self._read_net_raw()

    # -- Public API --------------------------------------------------------

    def snapshot(self) -> dict:
        """Return current system stats, cached for up to 1 second.

        Returns dict with keys:
            cpu_pcts   - list[float] per-core usage percentages (0-100)
            mem_total  - int, total RAM in KiB
            mem_used   - int, used RAM in KiB (total - available)
            mem_bufcache - int, buffers+cached in KiB
            swap_total - int, total swap in KiB
            swap_used  - int, used swap in KiB
            load_1     - float, 1-min load average
            load_5     - float, 5-min load average
            load_15    - float, 15-min load average
            uptime     - float, seconds since boot
            tasks_total - int, total running tasks/threads
            disk_read_kb - float, disk read KiB/s across all block devices
            disk_write_kb - float, disk write KiB/s across all block devices
            net_rx_kb  - float, network receive KiB/s
            net_tx_kb  - float, network transmit KiB/s
            ollama_models - list[dict], loaded ollama models with keys
                           name, size_gb, vram_pct, until
        """
        if not AVAILABLE:
            return self._empty()
        now = time.monotonic()
        if self._cache and (now - self._cache_time) < self._interval:
            return self._cache
        stats = self._collect()
        self._cache = stats
        self._cache_time = now
        return stats

    @property
    def cpu_count(self) -> int:
        if not AVAILABLE:
            return 0
        return len(self._prev_cpu)

    # -- Internals ---------------------------------------------------------

    def _collect(self) -> dict:
        now = time.monotonic()
        elapsed = now - self._prev_time if self._prev_time > 0 else 1.0
        if elapsed <= 0:
            elapsed = 1.0

        cpu_pcts = self._read_cpu_pcts()
        mem = self._read_meminfo()
        load = self._read_loadavg()
        uptime = self._read_uptime()
        disk = self._read_disk_rate(elapsed)
        net = self._read_net_rate(elapsed)
        ollama = self._read_ollama()

        self._prev_time = now
        return {
            "cpu_pcts": cpu_pcts,
            **mem,
            **load,
            "uptime": uptime,
            **disk,
            **net,
            "ollama_models": ollama,
        }

    def _read_cpu_raw(self) -> list[tuple[int, int]]:
        """Read per-core (idle, total) from /proc/stat."""
        cores: list[tuple[int, int]] = []
        try:
            with open(_PROC_STAT) as f:
                for line in f:
                    if line.startswith("cpu") and not line.startswith("cpu "):
                        parts = line.split()
                        if len(parts) >= 5:
                            vals = [int(x) for x in parts[1:]]
                            total = sum(vals)
                            idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                            cores.append((idle, total))
        except OSError:
            logger.debug("Failed to read /proc/stat", exc_info=True)
        return cores

    def _read_cpu_pcts(self) -> list[float]:
        cur = self._read_cpu_raw()
        pcts: list[float] = []
        for i in range(min(len(cur), len(self._prev_cpu))):
            d_idle = cur[i][0] - self._prev_cpu[i][0]
            d_total = cur[i][1] - self._prev_cpu[i][1]
            if d_total > 0:
                pcts.append(round((1.0 - d_idle / d_total) * 100.0, 1))
            else:
                pcts.append(0.0)
        self._prev_cpu = cur
        return pcts

    def _read_meminfo(self) -> dict:
        info: dict[str, int] = {}
        try:
            with open(_PROC_MEMINFO) as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 2:
                        key = parts[0].rstrip(":")
                        info[key] = int(parts[1])
        except OSError:
            logger.debug("Failed to read /proc/meminfo", exc_info=True)
        mem_total = info.get("MemTotal", 0)
        mem_avail = info.get("MemAvailable", info.get("MemFree", 0))
        buffers = info.get("Buffers", 0)
        cached = info.get("Cached", 0)
        swap_total = info.get("SwapTotal", 0)
        swap_free = info.get("SwapFree", 0)
        return {
            "mem_total": mem_total,
            "mem_used": mem_total - mem_avail,
            "mem_bufcache": buffers + cached,
            "swap_total": swap_total,
            "swap_used": swap_total - swap_free,
        }

    def _read_loadavg(self) -> dict:
        try:
            with open(_PROC_LOADAVG) as f:
                parts = f.read().split()
            tasks_str = parts[3] if len(parts) > 3 else "0/0"
            tasks_total = int(tasks_str.split("/")[1]) if "/" in tasks_str else 0
            return {
                "load_1": float(parts[0]),
                "load_5": float(parts[1]),
                "load_15": float(parts[2]),
                "tasks_total": tasks_total,
            }
        except (OSError, IndexError, ValueError):
            return {"load_1": 0.0, "load_5": 0.0, "load_15": 0.0,
                    "tasks_total": 0}

    def _read_uptime(self) -> float:
        try:
            with open(_PROC_UPTIME) as f:
                return float(f.read().split()[0])
        except (OSError, IndexError, ValueError):
            return 0.0

    def _read_disk_raw(self) -> dict[str, tuple[int, int]]:
        """Read per-device (rd_sectors, wr_sectors) from /proc/diskstats."""
        result: dict[str, tuple[int, int]] = {}
        try:
            with open(_PROC_DISKSTATS) as f:
                for line in f:
                    parts = line.split()
                    if len(parts) < 14:
                        continue
                    name = parts[2]
                    if any(c.isdigit() for c in name) and not name.startswith("nvme"):
                        continue
                    if name.startswith("nvme") and "p" in name.split("nvme", 1)[1]:
                        continue
                    if name.startswith(("loop", "ram", "dm-")):
                        continue
                    rd_sectors = int(parts[5])
                    wr_sectors = int(parts[9])
                    result[name] = (rd_sectors, wr_sectors)
        except OSError:
            logger.debug("Failed to read /proc/diskstats", exc_info=True)
        return result

    def _read_disk_rate(self, elapsed: float) -> dict:
        """Compute disk read/write KiB/s from sector deltas."""
        cur = self._read_disk_raw()
        total_rd = 0
        total_wr = 0
        for dev, (rd, wr) in cur.items():
            if dev in self._prev_disk:
                prev_rd, prev_wr = self._prev_disk[dev]
                total_rd += max(0, rd - prev_rd)
                total_wr += max(0, wr - prev_wr)
        self._prev_disk = cur
        sector_bytes = 512
        return {
            "disk_read_kb": round(total_rd * sector_bytes / 1024.0 / elapsed, 1),
            "disk_write_kb": round(total_wr * sector_bytes / 1024.0 / elapsed, 1),
        }

    def _read_net_raw(self) -> tuple[int, int]:
        """Read total rx/tx bytes from /proc/net/dev (excluding lo)."""
        total_rx = 0
        total_tx = 0
        try:
            with open(_PROC_NET_DEV) as f:
                for line in f:
                    line = line.strip()
                    if ":" not in line:
                        continue
                    iface, data = line.split(":", 1)
                    iface = iface.strip()
                    if iface == "lo":
                        continue
                    cols = data.split()
                    if len(cols) >= 10:
                        total_rx += int(cols[0])
                        total_tx += int(cols[8])
        except OSError:
            logger.debug("Failed to read /proc/net/dev", exc_info=True)
        return (total_rx, total_tx)

    def _read_net_rate(self, elapsed: float) -> dict:
        """Compute network rx/tx KiB/s from byte deltas."""
        cur = self._read_net_raw()
        d_rx = max(0, cur[0] - self._prev_net[0])
        d_tx = max(0, cur[1] - self._prev_net[1])
        self._prev_net = cur
        return {
            "net_rx_kb": round(d_rx / 1024.0 / elapsed, 1),
            "net_tx_kb": round(d_tx / 1024.0 / elapsed, 1),
        }

    def _read_ollama(self) -> list[dict]:
        """Query ``ollama ps`` for loaded models, cached for 5 seconds."""
        now = time.monotonic()
        if self._ollama_cache is not None and (now - self._ollama_cache_time) < self._ollama_interval:
            return self._ollama_cache
        models: list[dict] = []
        try:
            result = subprocess.run(
                ["ollama", "ps"],
                capture_output=True, text=True, timeout=3,
            )
            if result.returncode == 0:
                lines = result.stdout.strip().splitlines()
                if lines:
                    hdr = lines[0]
                    col_starts = []
                    for keyword in ("NAME", "ID", "SIZE", "PROCESSOR", "UNTIL"):
                        idx = hdr.find(keyword)
                        if idx >= 0:
                            col_starts.append(idx)
                    col_starts.sort()
                    for line in lines[1:]:
                        if not line.strip():
                            continue
                        fields: list[str] = []
                        for j, start in enumerate(col_starts):
                            end = col_starts[j + 1] if j + 1 < len(col_starts) else len(line)
                            fields.append(line[start:end].strip())
                        if len(fields) < 5:
                            continue
                        name = fields[0]
                        size_str = fields[2]
                        try:
                            num = float(size_str.split()[0])
                            if "MB" in size_str.upper():
                                num /= 1024.0
                        except (ValueError, IndexError):
                            num = 0.0
                        processor = fields[3]
                        vram_pct = 0.0
                        if "GPU" in processor.upper():
                            for tok in processor.split():
                                if tok.endswith("%"):
                                    try:
                                        vram_pct = float(tok.rstrip("%"))
                                    except ValueError:
                                        pass
                            if vram_pct == 0.0:
                                vram_pct = 100.0
                        until = fields[4]
                        models.append({
                            "name": name,
                            "size_gb": round(num, 1),
                            "vram_pct": vram_pct,
                            "until": until,
                        })
        except (OSError, subprocess.TimeoutExpired):
            logger.debug("Failed to query ollama ps", exc_info=True)
        self._ollama_cache = models
        self._ollama_cache_time = now
        return models

    def _empty(self) -> dict:
        return {
            "cpu_pcts": [],
            "mem_total": 0,
            "mem_used": 0,
            "mem_bufcache": 0,
            "swap_total": 0,
            "swap_used": 0,
            "load_1": 0.0,
            "load_5": 0.0,
            "load_15": 0.0,
            "uptime": 0.0,
            "tasks_total": 0,
            "disk_read_kb": 0.0,
            "disk_write_kb": 0.0,
            "net_rx_kb": 0.0,
            "net_tx_kb": 0.0,
            "ollama_models": [],
        }


def format_uptime(seconds: float) -> str:
    """Format uptime seconds as 'Xd HH:MM' or 'HH:MM:SS'."""
    days = int(seconds // 86400)
    rem = int(seconds) % 86400
    hours = rem // 3600
    mins = (rem % 3600) // 60
    secs = rem % 60
    if days > 0:
        return f"{days}d {hours:02d}:{mins:02d}"
    return f"{hours:02d}:{mins:02d}:{secs:02d}"
