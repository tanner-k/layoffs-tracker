from __future__ import annotations

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "infra" / "wifi-watchdog"


def run(tmp: Path, online: bool, uptime_s: int) -> list[str]:
    """Run one check with fake ping/ip/systemctl; return the systemctl calls so far."""
    bin_ = tmp / "bin"
    bin_.mkdir(exist_ok=True)
    fakes = {
        "ping": f"exit {0 if online else 1}",
        "ip": "exit 0",
        "systemctl": f'echo "$*" >> {tmp / "calls"}',
    }
    for name, body in fakes.items():
        (bin_ / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_ / name).chmod(0o755)
    (tmp / "uptime").write_text(f"{uptime_s}.50 100.00\n")
    env = {
        "PATH": f"{bin_}:{os.environ['PATH']}",
        "STATE": str(tmp / "fails"),
        "UPTIME_FILE": str(tmp / "uptime"),
    }
    subprocess.run(["bash", str(SCRIPT)], env=env, check=True, capture_output=True)
    calls = tmp / "calls"
    return calls.read_text().splitlines() if calls.exists() else []


def test_restarts_wifi_after_three_misses_then_reboots_after_five(tmp_path: Path) -> None:
    calls = [run(tmp_path, online=False, uptime_s=7200) for _ in range(5)]
    assert calls[1] == []
    assert calls[2] == ["restart netplan-wpa-wlp1s0.service systemd-networkd.service"]
    assert calls[3] == calls[2]
    assert calls[4][-1] == "reboot"


def test_a_good_check_resets_the_count(tmp_path: Path) -> None:
    for _ in range(2):
        run(tmp_path, online=False, uptime_s=7200)
    run(tmp_path, online=True, uptime_s=7200)
    assert run(tmp_path, online=False, uptime_s=7200) == []
    assert not (tmp_path / "calls").exists()


def test_never_reboots_in_the_first_hour(tmp_path: Path) -> None:
    calls = [run(tmp_path, online=False, uptime_s=1800) for _ in range(6)]
    assert "reboot" not in calls[-1]
