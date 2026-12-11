import re
from pathlib import Path

# Files that macOS and Windows leave on a stick: ".DS_Store", "._x", Office lock files "~$x",
# Word temp files "~WRLxxxx.tmp", "desktop.ini", "Thumbs.db".
SYSTEM_FILES = ("desktop.ini", "thumbs.db")
DEFAULT_OUTPUT = "output.txt"
TEAM_ID = "C"

# Course naming (Carles, 10-Dec-26): the round's file is MTP-F26-<Competition>-<Team>-TX.txt
# (NM: one common MTP-F26-NM-TX.txt) and the received copy goes back with TX -> RX.
COURSE_TX = re.compile(r"^(MTP-F26-.+)-TX(\.txt)$", re.IGNORECASE)
COURSE_RX = re.compile(r"-RX\.txt$", re.IGNORECASE)


def course_rx_name(mode: str, dev: str | None = None) -> str:
    """The receiver's file name for a mode: the round's ...-TX.txt on this stick with TX -> RX if
    there is one for this mode (both boxes get the round file), else MTP-F26-<MODE>-C-RX.txt
    (NM: MTP-F26-NM-RX.txt)."""
    mode = mode.upper()
    if dev and Path(dev).is_dir():
        found = []
        for entry in Path(dev).iterdir():
            match = COURSE_TX.match(entry.name)
            if match and entry.is_file() and match.group(1).upper().split("-")[2] == mode:
                found.append((entry.stat().st_size, entry.name, match))
        if found:
            match = max(found)[2]
            return f"{match.group(1)}-RX{match.group(2)}"
    return "MTP-F26-NM-RX.txt" if mode == "NM" else f"MTP-F26-{mode}-{TEAM_ID}-RX.txt"


def output_path(dev: str, name: str | None = None, mode: str | None = None) -> Path | None:
    """Where the receiver writes: <stick>/<name>, a plain file name. Without a name: the course
    name for the mode (course_rx_name), or output.txt without a mode."""
    name = name or (course_rx_name(mode, dev) if mode else DEFAULT_OUTPUT)
    if "/" in name or "\\" in name or name in (".", "..") or name.startswith("."):
        return None
    return Path(dev) / name

def read_file_from_usb(dev: str) -> Path | None:
    path = Path(dev)

    if not path.is_dir():
        return None

    files = sorted(
        entry for entry in path.iterdir()
        if entry.is_file()
        and not entry.name.startswith((".", "~"))
        and entry.name.lower() not in SYSTEM_FILES
    )

    if not files:
        return None

    # The file to send is a .txt; with several, take the largest. Our own received file from an
    # earlier round (output.txt, ...-RX.txt) is skipped while another .txt is there (a stick reused
    # as RX, then as TX).
    txt = [entry for entry in files if entry.suffix.lower() == ".txt"]
    fresh = [entry for entry in txt
             if entry.name.lower() != DEFAULT_OUTPUT and not COURSE_RX.search(entry.name)]
    if fresh or txt:
        return max(fresh or txt, key=lambda entry: entry.stat().st_size)

    return files[0]
