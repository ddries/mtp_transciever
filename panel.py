#!/usr/bin/env python3
"""Team C box panel: runs the transceiver offline from the box's own button, switch and LEDs.

Started at boot by a systemd user service (tools/teamc-panel.service, installed by tools/install-panel.sh):
no SSH, no WiFi, nothing to type. main.py and the modes are not changed: a GO press starts
    .venv/bin/python -u main.py --mode <mode> --role <role> [--panel-args ...]
exactly as by hand, and STOP is the same as Ctrl+C.

  GO/STOP button   GPIO 17 to GND   idle: GO = read the mode switch, start main.py
                                    running: STOP = Ctrl+C to main.py (NM saves its file), main.py unmounts
  mode switch      ON-OFF-ON        GPIO 23 to GND = NM, GPIO 16 to GND = MRM, centre = SRI (--centre)
  role             config.json      "tx_rx_mode" (C1 tx, C2 rx); --role-switch reads GPIO 27 (to GND = TX)
  activity LED     GPIO 5 (green)   blinks while main.py runs (Tx/Rx); fast flicker while stopping
  status LED       GPIO 6 (red)     on = ready / last run OK; slow blink = stopped by STOP; fast blink = failed (see the log)
The Pi's pull-ups are turned on here (gpiozero), so config.txt needs no gpio= line. Everything is written
to ~/teamc-run.log (main.py's own output too), so the run can be read afterwards or in the board viewer.

  python3 panel.py           run (the service does this)
  python3 panel.py --check   only print button / switch changes and light the LEDs: never starts main.py
                             (stop the service first: systemctl --user stop teamc-panel)
Uses the system Python (Pi OS ships gpiozero + lgpio); main.py keeps its own .venv.
"""

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PIN_GOSTOP, PIN_ROLE, PIN_NM, PIN_MRM, PIN_ACT, PIN_STATUS = 17, 27, 23, 16, 5, 6
LOG_PATH = Path.home() / "teamc-run.log"
DEBOUNCE_S = 0.05      # contact bounce
REPRESS_S = 1.0        # a second press within this is ignored (no GO + STOP from one shaky press)
STOP_GRACE_S = 30.0    # after Ctrl+C: NM saves, main.py unmounts the stick; then SIGTERM, then SIGKILL


def mode_from(nm_closed: bool, mrm_closed: bool, centre: str) -> str:
    """The mode switch: NM wins if both read closed (a wiring fault), centre = neither."""
    if nm_closed:
        return "nm"
    if mrm_closed:
        return "mrm"
    return centre


def other_transceiver(exclude: int | None = None) -> int | None:
    """pid of a main.py started some other way (by hand over SSH), so two never share the radio."""
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) in (os.getpid(), exclude):
            continue
        try:
            argv = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(Path(a.decode(errors="replace")).name == "main.py" for a in argv[:3]) and b"python" in argv[0]:
            return int(entry.name)
    return None


class Panel:
    def __init__(self, centre="sri", role_switch=False, check=False, main_cmd=None, extra=(),
                 log_path=LOG_PATH, config_path=ROOT / "config.json"):
        from gpiozero import LED, Button
        self.centre, self.check, self.extra = centre, check, list(extra)
        self.main_cmd = main_cmd or [str(ROOT / ".venv" / "bin" / "python"), "-u", str(ROOT / "main.py")]
        self.log_path, self.config_path = Path(log_path), Path(config_path)
        self.btn = Button(PIN_GOSTOP, pull_up=True, bounce_time=DEBOUNCE_S)
        self.nm = Button(PIN_NM, pull_up=True, bounce_time=DEBOUNCE_S)
        self.mrm = Button(PIN_MRM, pull_up=True, bounce_time=DEBOUNCE_S)
        self.role_sw = Button(PIN_ROLE, pull_up=True, bounce_time=DEBOUNCE_S) if role_switch else None
        self.act, self.status = LED(PIN_ACT), LED(PIN_STATUS)
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.started = self.last_press = 0.0
        self.stopping = False
        self.btn.when_pressed = self.on_press
        self.btn.when_released = self.on_release
        for sw in (self.nm, self.mrm):
            sw.when_pressed = sw.when_released = self.on_mode
        if self.role_sw:
            self.role_sw.when_pressed = self.role_sw.when_released = self.on_role

    # ---------------------------------------------------------------------------------- helpers --
    def say(self, text: str) -> None:
        line = f"[{datetime.now():%H:%M:%S}]\tpanel: {text}"
        print(line, flush=True)
        if not self.check:
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass

    def mode(self) -> str:
        return mode_from(self.nm.is_pressed, self.mrm.is_pressed, self.centre)

    def role(self) -> str | None:
        if self.role_sw:
            return "tx" if self.role_sw.is_pressed else "rx"
        try:
            role = json.loads(self.config_path.read_text(encoding="utf-8")).get("tx_rx_mode")
        except (OSError, ValueError):
            return None
        return role if role in ("tx", "rx") else None

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def ready(self) -> None:
        self.act.off()
        self.status.on()
        self.say(f"ready: role {(self.role() or '?').upper()}, mode switch {self.mode().upper()}; press GO")

    # --------------------------------------------------------------------------------- controls --
    def on_press(self) -> None:
        now = time.monotonic()
        with self.lock:
            if now - self.last_press < REPRESS_S:
                return
            self.last_press = now
            if self.check:
                self.act.on()
                self.say(f"GO/STOP pressed (mode switch {self.mode().upper()})")
            elif self.running():
                self.stop()
            else:
                self.start()

    def on_release(self) -> None:
        if self.check:
            self.act.off()
            self.say("GO/STOP released")

    def on_mode(self) -> None:
        mode = self.mode()
        if self.check:
            self.status.value = mode != self.centre
        self.say(f"mode switch -> {mode.upper()}" + (" (used at the next GO)" if self.running() else ""))

    def on_role(self) -> None:
        self.say(f"role switch -> {self.role().upper()}")

    # ------------------------------------------------------------------------------- main.py ----
    def start(self) -> None:
        mode, role = self.mode(), self.role()
        if role is None:
            return self.fail(f"no role: set \"tx_rx_mode\": \"tx\" or \"rx\" in {self.config_path}")
        other = other_transceiver()
        if other:
            return self.fail(f"main.py already runs (pid {other}, started by hand?): stop it first")
        cmd = self.main_cmd + ["--mode", mode, "--role", role] + self.extra
        self.say(f"GO: {mode.upper()} as {role.upper()}: {shlex.join(cmd)}")
        try:
            log = open(self.log_path, "a", encoding="utf-8", buffering=1)
            self.proc = subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                         start_new_session=True, env={**os.environ, "PYTHONUNBUFFERED": "1"})
        except OSError as error:
            return self.fail(f"cannot start main.py: {error}")
        self.started, self.stopping = time.monotonic(), False
        self.status.off()
        self.act.blink(0.25, 0.25)
        threading.Thread(target=self.wait_main, args=(self.proc, log), daemon=True).start()

    def wait_main(self, proc: subprocess.Popen, log) -> None:
        rc = proc.wait()
        log.close()
        with self.lock:
            if proc is not self.proc:
                return
            took = time.monotonic() - self.started
            self.act.off()
            how = "after STOP" if self.stopping else "by itself"
            if rc == 0:
                self.status.on()
                self.say(f"main.py ended {how} after {took:.1f} s: OK (status LED on)")
            elif self.stopping:
                # STOP pressed: QM/SRI/MRM do not catch Ctrl+C, so main.py prints a KeyboardInterrupt traceback
                # and exits with -2. The user ended it: not an error. NM catches it and returns 0 (OK above).
                self.status.blink(1.0, 1.0)
                self.say(f"main.py stopped by STOP after {took:.1f} s (code {rc}; a KeyboardInterrupt traceback "
                         f"above is Python's normal reaction to Ctrl+C, not a crash): nothing more was saved "
                         f"(status LED slow blink)")
            else:
                self.status.blink(0.1, 0.1)
                self.say(f"main.py ended {how} after {took:.1f} s with code {rc}: FAILED (status LED fast blink)")

    def stop(self) -> None:
        proc = self.proc
        self.stopping = True
        self.say("STOP: Ctrl+C to main.py")
        self.act.blink(0.08, 0.08)
        self.signal(proc, signal.SIGINT)

        def escalate():
            for sig, wait in ((signal.SIGTERM, STOP_GRACE_S), (signal.SIGKILL, 5.0)):
                try:
                    proc.wait(wait)
                    return
                except subprocess.TimeoutExpired:
                    self.say(f"main.py still running after {wait:.0f} s: {sig.name}")
                    self.signal(proc, sig)
        threading.Thread(target=escalate, daemon=True).start()

    @staticmethod
    def signal(proc: subprocess.Popen, sig: int) -> None:
        """To the whole process group, like Ctrl+C in a terminal."""
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def fail(self, text: str) -> None:
        self.status.blink(0.1, 0.1)
        self.say(f"FAILED: {text}")

    def shutdown(self) -> None:
        """The service stops (or Ctrl+C on panel.py): end a run cleanly, LEDs off."""
        with self.lock:
            proc = self.proc if self.running() else None
            if proc:
                self.stop()
        if proc:
            try:
                proc.wait(STOP_GRACE_S + 6)
            except subprocess.TimeoutExpired:
                pass
        self.act.off()
        self.status.off()

    def close(self) -> None:
        for dev in (self.btn, self.nm, self.mrm, self.role_sw, self.act, self.status):
            if dev is not None:
                dev.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Team C box panel: GO/STOP, mode switch, LEDs -> main.py")
    parser.add_argument("--check", action="store_true", help="print button/switch changes only (no main.py)")
    parser.add_argument("--centre", choices=("sri", "qm"), default="sri", help="mode of the switch's centre")
    parser.add_argument("--role-switch", action="store_true", help="role from the switch on GPIO 27, not config.json")
    parser.add_argument("--panel-args", default="", help='extra main.py arguments, e.g. "--out test.txt"')
    args = parser.parse_args(argv)

    panel = Panel(centre=args.centre, role_switch=args.role_switch, check=args.check,
                  extra=shlex.split(args.panel_args))
    done = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: done.set())
    if args.check:
        panel.say(f"check: press GO/STOP, move the mode switch (now {panel.mode().upper()}); Ctrl+C to quit")
    else:
        panel.ready()
    done.wait()
    panel.say("panel stopping")
    panel.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
