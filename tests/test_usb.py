import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mtp.usb import course_rx_name, output_path, read_file_from_usb


class ReadFileFromUsb(unittest.TestCase):
    def stick(self, files: dict[str, int]) -> Path:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, size in files.items():
            (root / name).write_bytes(b"x" * size)
        return root

    def test_skips_windows_and_mac_leftovers(self):
        # A stick used on Windows: lock files, Word temp files, desktop.ini sort before "test.txt"
        root = self.stick({"desktop.ini": 82, "~$Trabajo.pptx": 165, "~WRL3792.tmp": 626279,
                           ".DS_Store": 10, "._test.txt": 4096, "test.txt": 35149})
        self.assertEqual(read_file_from_usb(str(root)).name, "test.txt")

    def test_largest_txt_wins(self):
        root = self.stick({"a.txt": 10, "b.TXT": 500, "c.txt": 20, "notes.docx": 9999})
        self.assertEqual(read_file_from_usb(str(root)).name, "b.TXT")

    def test_old_output_txt_is_not_sent(self):
        # The stick was RX last round (output.txt, 1 MB) and now holds the new, smaller file
        root = self.stick({"output.txt": 1_000_000, "round2.txt": 500_000})
        self.assertEqual(read_file_from_usb(str(root)).name, "round2.txt")
        only = self.stick({"OUTPUT.TXT": 10})
        self.assertEqual(read_file_from_usb(str(only)).name, "OUTPUT.TXT")

    def test_old_rx_file_is_not_sent(self):
        # Last round's received copy (same size as the round file) must not be sent back
        root = self.stick({"MTP-F26-SRI-C-RX.txt": 900_000, "MTP-F26-MRM-C-TX.txt": 800_000})
        self.assertEqual(read_file_from_usb(str(root)).name, "MTP-F26-MRM-C-TX.txt")
        both = self.stick({"MTP-F26-SRI-C-TX.txt": 900_000, "mtp-f26-sri-c-rx.TXT": 900_000})
        self.assertEqual(read_file_from_usb(str(both)).name, "MTP-F26-SRI-C-TX.txt")

    def test_no_txt_falls_back_to_first_file(self):
        root = self.stick({"b.bin": 1, "a.bin": 2})
        self.assertEqual(read_file_from_usb(str(root)).name, "a.bin")

    def test_empty_or_only_leftovers(self):
        self.assertIsNone(read_file_from_usb(str(self.stick({}))))
        self.assertIsNone(read_file_from_usb(str(self.stick({"desktop.ini": 1, "~$x.docx": 1}))))
        self.assertIsNone(read_file_from_usb("/nonexistent/stick"))


class CourseRxName(unittest.TestCase):
    """Carles, 10-Dec-26: return the round's file with TX -> RX."""

    def stick(self, files: dict[str, int]) -> Path:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, size in files.items():
            (root / name).write_bytes(b"x" * size)
        return root

    def test_default_names_per_mode(self):
        empty = str(self.stick({}))
        for mode, name in (("sri", "MTP-F26-SRI-C-RX.txt"), ("MRM", "MTP-F26-MRM-C-RX.txt"),
                           ("qm", "MTP-F26-QM-C-RX.txt"), ("nm", "MTP-F26-NM-RX.txt")):
            with self.subTest(mode=mode):
                self.assertEqual(course_rx_name(mode, empty), name)
                self.assertEqual(course_rx_name(mode), name)
                self.assertEqual(output_path(empty, None, mode), Path(empty) / name)

    def test_name_follows_the_round_file_on_the_stick(self):
        root = self.stick({"MTP-F26-SRI-C-TX.txt": 10, "MTP-F26-MRM-C-TX.txt": 20, "x.txt": 30})
        self.assertEqual(course_rx_name("SRI", str(root)), "MTP-F26-SRI-C-RX.txt")
        self.assertEqual(course_rx_name("MRM", str(root)), "MTP-F26-MRM-C-RX.txt")
        # Another spelling of the same round keeps its spelling; a file of another mode is ignored
        other = self.stick({"MTP-F26-SRI-C-TX.TXT": 10, "MTP-F26-MRM-C-TX.txt": 20})
        self.assertEqual(course_rx_name("SRI", str(other)), "MTP-F26-SRI-C-RX.TXT")
        self.assertEqual(course_rx_name("NM", str(other)), "MTP-F26-NM-RX.txt")
        # The pretest file is not the SRI round's file
        pre = self.stick({"MTP-F26-SRIPRE-C-TX.txt": 10})
        self.assertEqual(course_rx_name("SRI", str(pre)), "MTP-F26-SRI-C-RX.txt")

    def test_explicit_name_and_no_mode(self):
        root = str(self.stick({"MTP-F26-SRI-C-TX.txt": 10}))
        self.assertEqual(output_path(root, "test.txt", "SRI").name, "test.txt")
        self.assertEqual(output_path(root).name, "output.txt")
        self.assertIsNone(output_path(root, "../x.txt", "SRI"))


if __name__ == "__main__":
    unittest.main()
