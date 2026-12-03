"""panel.py with gpiozero's mock pins and a stand-in for main.py (no radio, no stick).

Skipped where gpiozero is not installed (the .venv); run on a Pi with the system Python:
    python3 -m unittest tests.test_panel
"""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

try:
    from gpiozero import Device
    from gpiozero.pins.mock import MockFactory
except ImportError:            # the .venv has no gpiozero: panel.py runs on the system Python
    Device = None

import panel

# Stand-in for main.py: prints its arguments; "--mode nm" runs until Ctrl+C (then exit 0, like NM's STOP),
# "--mode qm" waits like a receiver with no sender and does not catch Ctrl+C (exit -2, like QM/SRI/MRM),
# "--mode mrm" fails (exit 1), anything else finishes by itself after 0.3 s.
FAKE_MAIN = r"""
import signal, sys, time
print("fake main", " ".join(sys.argv[1:]), flush=True)
mode = sys.argv[sys.argv.index("--mode") + 1]
if mode == "nm":
    try:
        time.sleep(20)
    except KeyboardInterrupt:
        print("fake main: STOP", flush=True)
        sys.exit(0)
    sys.exit(3)
if mode == "qm":
    time.sleep(20)
sys.exit(1 if mode == "mrm" else 0)
"""


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@unittest.skipIf(Device is None, "gpiozero not installed (run with the system python3 on a Pi)")
class PanelTest(unittest.TestCase):
    def setUp(self):
        Device.pin_factory = MockFactory()
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.dir / "run.log"
        self.config = self.dir / "config.json"
        self.config.write_text(json.dumps({"tx_rx_mode": "tx"}))
        self.saved_repress = panel.REPRESS_S
        panel.REPRESS_S = 0.0
        self.p = panel.Panel(main_cmd=[sys.executable, "-u", "-c", FAKE_MAIN], log_path=self.log,
                             config_path=self.config)
        self.pin = Device.pin_factory.pin

    def tearDown(self):
        self.p.shutdown()
        self.p.close()
        panel.REPRESS_S = self.saved_repress
        Device.pin_factory.reset()

    def press(self):
        self.pin(17).drive_low()
        time.sleep(0.1)
        self.pin(17).drive_high()
        time.sleep(0.1)

    def log_text(self):
        return self.log.read_text() if self.log.exists() else ""

    def test_mode_switch(self):
        self.assertEqual(panel.mode_from(False, False, "sri"), "sri")
        self.assertEqual(panel.mode_from(True, False, "sri"), "nm")
        self.assertEqual(panel.mode_from(False, True, "sri"), "mrm")
        self.assertEqual(panel.mode_from(True, True, "sri"), "nm")
        self.assertEqual(panel.mode_from(False, False, "qm"), "qm")
        self.assertEqual(self.p.mode(), "sri")                       # pull-ups: both lines high = centre
        self.pin(16).drive_low()
        self.assertEqual(self.p.mode(), "mrm")
        self.pin(23).drive_low()
        self.assertEqual(self.p.mode(), "nm")

    def test_go_runs_main_and_ends_by_itself(self):
        self.press()
        self.assertTrue(wait_for(lambda: "ended by itself" in self.log_text()), self.log_text())
        text = self.log_text()
        self.assertIn("fake main --mode sri --role tx", text)          # main.py's own output lands in the log
        self.assertIn("OK (status LED on)", text)
        self.assertTrue(self.p.status.is_lit)
        self.assertFalse(self.p.act.is_lit)

    def test_stop_is_ctrl_c(self):
        self.pin(23).drive_low()                                       # NM
        self.press()
        self.assertTrue(wait_for(lambda: "fake main --mode nm" in self.log_text()))
        self.assertTrue(self.p.running())
        self.press()                                                   # STOP
        self.assertTrue(wait_for(lambda: "ended after STOP" in self.log_text()), self.log_text())
        text = self.log_text()
        self.assertIn("fake main: STOP", text)
        self.assertIn("OK (status LED on)", text)

    def test_failure_blinks_status(self):
        self.pin(16).drive_low()                                       # MRM: the stand-in fails
        self.press()
        self.assertTrue(wait_for(lambda: "FAILED (status LED fast blink)" in self.log_text()), self.log_text())
        self.assertIn("with code 1", self.log_text())

    def test_stop_of_a_waiting_receiver_is_not_a_failure(self):
        self.p.centre = "qm"                                           # waits, does not catch Ctrl+C
        self.press()
        self.assertTrue(wait_for(lambda: "fake main --mode qm" in self.log_text()))
        self.press()                                                   # STOP
        self.assertTrue(wait_for(lambda: "stopped by STOP" in self.log_text()), self.log_text())
        text = self.log_text()
        self.assertIn("code -2", text)
        self.assertIn("status LED slow blink", text)
        self.assertNotIn("FAILED", text)

    def test_quick_second_press_is_ignored(self):
        panel.REPRESS_S = 1.0
        self.pin(23).drive_low()
        self.press()
        self.press()                                                   # 0.2 s later: bounce, not STOP
        time.sleep(0.3)
        self.assertTrue(self.p.running())
        self.assertNotIn("panel: STOP", self.log_text())

    def test_no_role_refuses(self):
        self.config.write_text("{}")
        self.press()
        self.assertTrue(wait_for(lambda: "FAILED: no role" in self.log_text()))
        self.assertIsNone(self.p.proc)


if __name__ == "__main__":
    unittest.main()
