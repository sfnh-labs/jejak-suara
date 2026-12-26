"""The shell scripts that run the pipeline on a macOS or Linux host.

Everything here runs in a throwaway folder with a stub Python, Ollama check
and systemctl: no stage runs, nothing is pushed, no unit is registered.
"""
import os
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="bash hosts only")


def stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


@pytest.fixture
def host(tmp_path):
    """A repo folder and a run(script, *args, **env) that uses the stubs."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    for name in ("publish_local.sh", "register_publish_timer.sh", "register_telegram_service.sh"):
        shutil.copy(SCRIPTS / name, repo / "scripts" / name)
    (repo / "jejak.db").write_bytes(b"\0" * 2_000_000)
    (repo / ".env").write_text("DATABASE_URL=stub\n")
    stub(repo / ".venv/bin/python", f'echo "$@" >> "{tmp_path}/stages"\n')
    for name in ("curl", "loginctl", "npm"):
        stub(tmp_path / "bin" / name, "exit 0\n")
    stub(tmp_path / "bin/systemctl", f'echo "$@" >> "{tmp_path}/systemctl"\n')

    def run(script, *args, **env):
        # publish_local.sh puts $HOME/.local/bin first, so the stubs live there too.
        home = tmp_path / "home"
        if not home.exists():
            shutil.copytree(tmp_path / "bin", home / ".local/bin")
        base = {"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", "HOME": str(home), "USER": "tester",
                "JEJAK_CAFFEINATED": "1"}
        return subprocess.run(["/bin/bash", str(repo / "scripts" / script), *args],
                              env={**base, **env}, capture_output=True, text=True, timeout=60)

    run.repo, run.tmp = repo, tmp_path
    return run


def stages(host) -> str:
    f = host.tmp / "stages"
    return f.read_text() if f.exists() else ""


def test_push_0_never_pushes_even_with_no_stamp(host):
    r = host("publish_local.sh", PUSH="0")
    assert r.returncode == 0, r.stderr
    assert "jejak.cli ingest" in stages(host)
    assert "sync_to_neon" not in stages(host)
    assert not (host.repo / "scripts/.last_neon_push").exists()


def test_push_1_pushes_and_stamps_today(host):
    assert host("publish_local.sh", PUSH="1").returncode == 0
    assert "sync_to_neon.py --push" in stages(host)
    assert (host.repo / "scripts/.last_neon_push").read_text().strip() == date.today().isoformat()


def test_unset_push_still_catches_up_a_missed_day(host):
    stamp = host.repo / "scripts/.last_neon_push"
    stamp.write_text((date.today() - timedelta(days=3)).isoformat())
    assert host("publish_local.sh").returncode == 0
    assert "sync_to_neon.py --push" in stages(host)


def test_a_fresh_lock_skips_the_run_and_a_stale_one_does_not(host):
    lock = host.repo / "scripts/.publish_local.lock"
    lock.touch()
    host("publish_local.sh", PUSH="0")
    assert stages(host) == ""
    old = lock.stat().st_mtime - 5 * 3600
    os.utime(lock, (old, old))
    host("publish_local.sh", PUSH="0")
    assert "jejak.cli ingest" in stages(host)


def test_an_empty_database_is_refused(host):
    (host.repo / "jejak.db").write_bytes(b"")
    assert host("publish_local.sh", PUSH="0").returncode == 1
    assert stages(host) == ""


def test_timer_unit(host):
    r = host("register_publish_timer.sh")
    assert r.returncode == 0, r.stderr
    units = host.tmp / "home/.config/systemd/user"
    service = (units / "jejak-publish.service").read_text()
    assert f"ExecStart=/bin/bash {host.repo}/scripts/publish_local.sh" in service
    assert "OnCalendar=*-*-* 05,11,18:00:00" in (units / "jejak-publish.timer").read_text()
    assert host("register_publish_timer.sh", "--remove").returncode == 0
    assert not list(units.glob("jejak-*"))


def test_telegram_service_needs_its_keys(host):
    assert host("register_telegram_service.sh").returncode == 1
    env = host.repo / "web/.env.local"
    env.parent.mkdir()
    env.write_text("JEJAK_DB=x\nTELEGRAM_BOT_TOKEN=x\nTELEGRAM_CHAT_ID=1\n")
    r = host("register_telegram_service.sh")
    assert r.returncode == 0, r.stderr
    unit = (host.tmp / "home/.config/systemd/user/jejak-telegram-bot.service").read_text()
    assert f"WorkingDirectory={host.repo}/web" in unit


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="needs systemd")
def test_systemd_accepts_the_units(host):
    env = host.repo / "web/.env.local"
    env.parent.mkdir()
    env.write_text("JEJAK_DB=x\nTELEGRAM_BOT_TOKEN=x\nTELEGRAM_CHAT_ID=1\n")
    assert host("register_publish_timer.sh").returncode == 0
    assert host("register_telegram_service.sh").returncode == 0
    units = host.tmp / "home/.config/systemd/user"
    for unit in sorted(units.iterdir()):
        r = subprocess.run(["systemd-analyze", "verify", "--man=no", str(unit)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    r = subprocess.run(["systemd-analyze", "calendar", "*-*-* 05,11,18:00:00"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
