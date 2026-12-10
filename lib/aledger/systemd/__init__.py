"""systemd — install/uninstall the aledger service. Never enable on boot.

Purpose: render + install a systemd unit for the Docker container.
Inputs: mode ('user' | 'system'), image, data root, port.
Outputs: unit file path. install() writes it, reloads daemon.
Invariants:
  - install() NEVER enables the service. It prints the exact command
    the user runs to enable it (`systemctl --user enable --now aledger`).
  - User mode is the default: ~/.config/systemd/user/aledger.service
  - System mode: /etc/systemd/system/aledger.service (needs root).
  - Auto-detect: user mode unless --system is passed and we are root
    or the caller explicitly requests it.
  - uninstall() stops (if running) + removes the unit + reloads.
    It never deletes $ALEDGER_DATA.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

__all__ = ["unit_dir", "render_unit", "install", "uninstall",
           "SERVICE_NAME"]

SERVICE_NAME = "aledger.service"
IMAGE = "aledger:latest"

UNIT_TEMPLATE = """[Unit]
Description=ALedger — plaintext home finance (Docker)
After=network-online.target docker.service
Wants=network-online.target
Requires=docker.service

[Service]
Type=simple
Restart=on-failure
RestartSec=10
Environment=ALEDGER_DATA={data_root}
ExecStart=/usr/bin/docker run --rm --name aledger \\
  -e ALEDGER_DATA=/data \\
  -e ALEDGER_IN_DOCKER=1 \\
  -e ALEDGER_WEB_HOST=0.0.0.0 \\
  -e ALEDGER_WEB_TOKEN_FILE=/run/secrets/aledger-web-token \\
  -v {data_root}:/data \\
  -v /run/user/%U:/run/user/%U \\
  -p 127.0.0.1:{port}:8080 \\
  {image}
ExecStop=/usr/bin/docker stop aledger
TimeoutStopSec=30

[Install]
WantedBy=default.target
"""


def unit_dir(mode: str) -> Path:
    """Unit directory for mode. Raises ValueError on unknown mode."""
    if mode == "user":
        xdg = os.environ.get("XDG_CONFIG_HOME",
                             str(Path.home() / ".config"))
        return Path(xdg) / "systemd" / "user"
    if mode == "system":
        return Path("/etc/systemd/system")
    raise ValueError(f"unknown mode {mode!r}; use 'user' or 'system'")


def render_unit(data_root: str, port: int = 8080,
                image: str = IMAGE) -> str:
    return UNIT_TEMPLATE.format(data_root=data_root, port=port, image=image)


def _systemctl(mode: str, *args: str) -> subprocess.CompletedProcess:
    cmd = ["systemctl"]
    if mode == "user":
        cmd.append("--user")
    cmd.extend(args)
    return subprocess.run(cmd, capture_output=True, text=True)


def install(mode: str = "user", data_root: str | None = None,
            port: int = 8080, image: str = IMAGE) -> Path:
    """Write the unit + daemon-reload. Does NOT enable/start.
    Returns the unit path. Prints the enable command to stdout."""
    root = data_root or str(Path.home() / ".aledger")
    directory = unit_dir(mode)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / SERVICE_NAME
    path.write_text(render_unit(root, port, image), encoding="utf-8")
    res = _systemctl(mode, "daemon-reload")
    if res.returncode != 0:
        # Never fail silently: a dead user systemd instance (e.g. no
        # logind session) used to swallow this and the unit never loaded.
        print(f"WARNING: systemctl daemon-reload failed "
              f"(rc={res.returncode}): {res.stderr.strip() or res.stdout.strip()}",
              file=sys.stderr)
        print("WARNING: unit file was written, but systemd did not pick "
              "it up. Start a user session and run "
              f"'systemctl {'--user ' if mode == 'user' else ''}daemon-reload'.",
              file=sys.stderr)
    enable = f"systemctl {'--user ' if mode == 'user' else ''}enable --now {SERVICE_NAME}"
    print(f"Installed {path}")
    print("NOT enabled on boot (by design). To enable and start:")
    print(f"  {enable}")
    return path


def uninstall(mode: str = "user") -> bool:
    """Stop + disable + remove the unit. Returns True if one existed."""
    _systemctl(mode, "stop", SERVICE_NAME)
    _systemctl(mode, "disable", SERVICE_NAME)
    path = unit_dir(mode) / SERVICE_NAME
    if not path.exists():
        return False
    path.unlink()
    _systemctl(mode, "daemon-reload")
    print(f"Removed {path} (data in $ALEDGER_DATA was NOT deleted)")
    return True


if __name__ == "__main__":
    print(render_unit(str(Path.home() / ".aledger")), file=sys.stdout)
