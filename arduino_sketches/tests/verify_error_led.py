#!/usr/bin/env python3
"""
Automated verification suite for SWAMN Firmware LED Error Reporting.

Checks:
  1. Byte-parity of SWAMN_ErrorLed.h across Boat (Nano 33 BLE) and Remote (ESP32).
  2. Metadata, bitmask non-aliasing, cycle-duration vs hold-ms, and per-board
     (group, subcode) pattern uniqueness parsed directly from SWAMN_ErrorLed.h.
  3. 1:1 documentation sync against:
       - arduino_sketches/LED_ERROR_CODES.md
       - arduino_sketches/SWAMN_Boat_Nano33BLE/WIRING.md
       - arduino_sketches/ESP32_LORA_SETUP.md
  4. Callsite wiring in SWAMN_Boat_Nano33BLE.ino (25 Boat error IDs) and
     SWAMN_Remote_ESP32.ino (22 Remote error IDs).
  5. Compiles and executes test_swamn_error_led.cpp via Windhawk clang++.exe
     into a temporary directory (cleaned up on exit).
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

CLANGXX = Path(r"C:\Program Files\Windhawk\Compiler\bin\clang++.exe")

SCRIPT_DIR = Path(__file__).resolve().parent
ARDUINO_DIR = SCRIPT_DIR.parent
REPO_ROOT = ARDUINO_DIR.parent

BOAT_DIR = ARDUINO_DIR / "SWAMN_Boat_Nano33BLE"
REMOTE_DIR = ARDUINO_DIR / "SWAMN_Remote_ESP32"

BOAT_HDR = BOAT_DIR / "SWAMN_ErrorLed.h"
REMOTE_HDR = REMOTE_DIR / "SWAMN_ErrorLed.h"
BOAT_INO = BOAT_DIR / "SWAMN_Boat_Nano33BLE.ino"
REMOTE_INO = REMOTE_DIR / "SWAMN_Remote_ESP32.ino"

DOC_MASTER = ARDUINO_DIR / "LED_ERROR_CODES.md"
DOC_WIRING = BOAT_DIR / "WIRING.md"
DOC_ESP32 = ARDUINO_DIR / "ESP32_LORA_SETUP.md"

CPP_TEST = SCRIPT_DIR / "test_swamn_error_led.cpp"

COLOR_MAP = {
    "SWAMN_RGB_OFF": "—",
    "SWAMN_RGB_RED": "Red",
    "SWAMN_RGB_GREEN": "Green",
    "SWAMN_RGB_YELLOW": "Yellow",
    "SWAMN_RGB_BLUE": "Blue",
    "SWAMN_RGB_MAGENTA": "Magenta",
    "SWAMN_RGB_CYAN": "Cyan",
    "SWAMN_RGB_WHITE": "White",
}

PRIO_MAP = {
    "PRIO_CRITICAL": 0,
    "PRIO_HARDWARE": 1,
    "PRIO_LINK_NAV": 2,
    "PRIO_PROTOCOL": 3,
}

BOARD_MAP = {
    "BOARD_BOAT": "Boat",
    "BOARD_REMOTE": "Remote",
    "BOARD_BOTH": "Both",
}

GROUP_EXPECTED_COLOR = {
    1: "Red",
    2: "Yellow",
    3: "Magenta",
    4: "Cyan",
    5: "White",
}


@dataclass(frozen=True)
class ErrorDef:
    err_id: int
    enum_name: str
    group: int
    subcode: int
    color_name: str
    prio: int
    board: str
    default_hold_ms: int

    @property
    def pattern(self) -> str:
        return f"{self.group} - {self.subcode}"

    @property
    def cycle_ms(self) -> int:
        if self.err_id == 0:
            return 0
        return (
            self.group * 350
            + max(0, self.group - 1) * 180
            + 400
            + self.subcode * 120
            + max(0, self.subcode - 1) * 160
            + 900
        )


def parse_error_header(header_path: Path) -> list[ErrorDef]:
    text = header_path.read_text(encoding="utf-8")

    enum_block_m = re.search(
        r"enum\s+SwamnErrorId\s*:\s*uint8_t\s*\{(.*?)\};", text, re.DOTALL
    )
    if not enum_block_m:
        raise AssertionError(f"Could not find SwamnErrorId enum in {header_path}")

    enum_ids: dict[str, int] = {}
    for name, val in re.findall(r"(ERR_[A-Z0-9_]+|SWAMN_ERR_COUNT)\s*=\s*(\d+)", enum_block_m.group(1)):
        enum_ids[name] = int(val)

    if enum_ids.get("ERR_NONE") != 0 or enum_ids.get("SWAMN_ERR_COUNT") != 35:
        raise AssertionError(f"Unexpected enum bounds: ERR_NONE={enum_ids.get('ERR_NONE')}, SWAMN_ERR_COUNT={enum_ids.get('SWAMN_ERR_COUNT')}")

    defs_block_m = re.search(
        r"static\s+const\s+SwamnErrorDef\s+defs\[SWAMN_ERR_COUNT\]\s*=\s*\{(.*?)\};",
        text,
        re.DOTALL,
    )
    if not defs_block_m:
        raise AssertionError(f"Could not find defs[SWAMN_ERR_COUNT] in {header_path}")

    row_re = re.compile(
        r"\{\s*(ERR_[A-Z0-9_]+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(SWAMN_RGB_[A-Z]+)\s*,"
        r"\s*(PRIO_[A-Z_]+)\s*,\s*(BOARD_[A-Z]+)\s*,\s*(\d+)\s*,\s*\"(ERR_[A-Z0-9_]+)\"\s*\}"
    )
    entries = row_re.findall(defs_block_m.group(1))
    if len(entries) != 35:
        raise AssertionError(f"Expected 35 defs entries, parsed {len(entries)}")

    parsed: list[ErrorDef] = []
    for idx, (enum_sym, grp, sub, col_sym, prio_sym, brd_sym, hold_s, str_name) in enumerate(entries):
        if enum_sym != str_name:
            raise AssertionError(f"Entry {idx}: enum {enum_sym} != string {str_name}")
        eid = enum_ids.get(enum_sym)
        if eid != idx:
            raise AssertionError(f"Entry {idx}: {enum_sym} has id {eid} != {idx}")
        if col_sym not in COLOR_MAP:
            raise AssertionError(f"Unknown color symbol {col_sym}")
        if prio_sym not in PRIO_MAP:
            raise AssertionError(f"Unknown prio symbol {prio_sym}")
        if brd_sym not in BOARD_MAP:
            raise AssertionError(f"Unknown board symbol {brd_sym}")

        parsed.append(
            ErrorDef(
                err_id=eid,
                enum_name=enum_sym,
                group=int(grp),
                subcode=int(sub),
                color_name=COLOR_MAP[col_sym],
                prio=PRIO_MAP[prio_sym],
                board=BOARD_MAP[brd_sym],
                default_hold_ms=int(hold_s),
            )
        )

    return parsed


def check_header_parity_and_uniqueness() -> list[ErrorDef]:
    if not BOAT_HDR.is_file():
        raise AssertionError(f"Missing Boat header: {BOAT_HDR}")
    if not REMOTE_HDR.is_file():
        raise AssertionError(f"Missing Remote header: {REMOTE_HDR}")

    boat_bytes = BOAT_HDR.read_bytes()
    remote_bytes = REMOTE_HDR.read_bytes()
    boat_sha = hashlib.sha256(boat_bytes).hexdigest()
    remote_sha = hashlib.sha256(remote_bytes).hexdigest()
    if boat_bytes != remote_bytes:
        raise AssertionError(
            f"SWAMN_ErrorLed.h mismatch between Boat ({boat_sha}) and Remote ({remote_sha})"
        )

    defs = parse_error_header(BOAT_HDR)
    active_defs = [d for d in defs if d.err_id != 0]
    assert len(active_defs) == 34

    boat_patterns: dict[tuple[int, int], str] = {}
    remote_patterns: dict[tuple[int, int], str] = {}

    for d in active_defs:
        if not (1 <= d.group <= 5 and 1 <= d.subcode <= 7):
            raise AssertionError(f"{d.enum_name}: invalid pattern ({d.group}, {d.subcode})")
        if d.color_name != GROUP_EXPECTED_COLOR[d.group]:
            raise AssertionError(
                f"{d.enum_name}: color {d.color_name} != expected {GROUP_EXPECTED_COLOR[d.group]}"
            )
        if d.default_hold_ms > 0 and d.default_hold_ms <= d.cycle_ms:
            raise AssertionError(
                f"{d.enum_name}: defaultHoldMs {d.default_hold_ms} <= cycle {d.cycle_ms}"
            )
        if d.board in ("Boat", "Both"):
            pat = (d.group, d.subcode)
            if pat in boat_patterns:
                raise AssertionError(
                    f"Duplicate Boat pattern {pat}: {boat_patterns[pat]} and {d.enum_name}"
                )
            boat_patterns[pat] = d.enum_name
        if d.board in ("Remote", "Both"):
            pat = (d.group, d.subcode)
            if pat in remote_patterns:
                raise AssertionError(
                    f"Duplicate Remote pattern {pat}: {remote_patterns[pat]} and {d.enum_name}"
                )
            remote_patterns[pat] = d.enum_name

    if len(boat_patterns) != 25:
        raise AssertionError(f"Expected 25 Boat error codes, found {len(boat_patterns)}")
    if len(remote_patterns) != 22:
        raise AssertionError(f"Expected 22 Remote error codes, found {len(remote_patterns)}")

    print(f"[OK] SWAMN_ErrorLed.h byte-parity verified (SHA-256 {boat_sha[:16]}...), "
          f"34 codes (25 Boat, 22 Remote), unique per-board patterns.")
    return active_defs


def _extract_markdown_table_rows(md_text: str, section_heading: str) -> list[list[str]]:
    idx = md_text.find(section_heading)
    if idx < 0:
        raise AssertionError(f"Heading not found: {section_heading}")
    sub = md_text[idx:]
    rows: list[list[str]] = []
    in_table = False
    for line in sub.splitlines():
        s = line.strip()
        if s.startswith("|"):
            in_table = True
            cols = [c.strip() for c in s.strip("|").split("|")]
            rows.append(cols)
        elif in_table:
            break
    if len(rows) < 3:
        raise AssertionError(f"Table under '{section_heading}' has too few rows ({len(rows)})")
    # Skip header and separator rows
    return rows[2:]


def _norm_code(s: str) -> str:
    return s.strip("`").strip()


def _parse_prio(s: str) -> int:
    m = re.match(r"`?(\d+)`?", s.strip())
    if not m:
        raise AssertionError(f"Cannot parse priority from '{s}'")
    return int(m.group(1))


def _parse_type_hold(s: str) -> int:
    st = s.strip()
    if st == "Persistent":
        return 0
    m = re.match(r"^Transient\s*\(`(\d+)\s*ms`\)$", st)
    if not m:
        raise AssertionError(f"Unexpected Type & Default Hold format: '{s}'")
    return int(m.group(1))


def check_docs_sync(defs: list[ErrorDef]) -> None:
    by_id = {d.err_id: d for d in defs}

    # 1. LED_ERROR_CODES.md (all 34 codes)
    master_text = DOC_MASTER.read_text(encoding="utf-8")
    master_rows = _extract_markdown_table_rows(
        master_text, "## 4. Complete Error Code Table (IDs 1–34)"
    )
    if len(master_rows) != 34:
        raise AssertionError(f"LED_ERROR_CODES.md: expected 34 rows, got {len(master_rows)}")

    seen_master: set[int] = set()
    for cols in master_rows:
        eid = int(cols[0])
        ename = _norm_code(cols[1])
        board = cols[2]
        pattern = _norm_code(cols[3])
        color = cols[4]
        prio = _parse_prio(cols[5])
        hold_ms = _parse_type_hold(cols[6])

        d = by_id[eid]
        expected_color = d.color_name if d.board in ("Boat", "Both") else "—"
        if (ename, board, pattern, color, prio, hold_ms) != (
            d.enum_name,
            d.board,
            d.pattern,
            expected_color,
            d.prio,
            d.default_hold_ms,
        ):
            raise AssertionError(
                f"LED_ERROR_CODES.md mismatch for ID {eid}: "
                f"got {(ename, board, pattern, color, prio, hold_ms)}, "
                f"expected {(d.enum_name, d.board, d.pattern, expected_color, d.prio, d.default_hold_ms)}"
            )
        seen_master.add(eid)
    if seen_master != set(by_id.keys()):
        raise AssertionError("LED_ERROR_CODES.md ID set mismatch")

    # 2. SWAMN_Boat_Nano33BLE/WIRING.md (25 Boat codes)
    wiring_text = DOC_WIRING.read_text(encoding="utf-8")
    wiring_rows = _extract_markdown_table_rows(
        wiring_text, "### Boat LED Error Code Table (25 Codes)"
    )
    expected_boat = {d.err_id: d for d in defs if d.board in ("Boat", "Both")}
    if len(wiring_rows) != len(expected_boat):
        raise AssertionError(f"WIRING.md: expected {len(expected_boat)} rows, got {len(wiring_rows)}")

    seen_wiring: set[int] = set()
    for cols in wiring_rows:
        eid = int(cols[0])
        ename = _norm_code(cols[1])
        pattern = _norm_code(cols[2])
        color = cols[3]
        prio = _parse_prio(cols[4])
        hold_ms = _parse_type_hold(cols[5])
        d = expected_boat[eid]
        if (ename, pattern, color, prio, hold_ms) != (
            d.enum_name,
            d.pattern,
            d.color_name,
            d.prio,
            d.default_hold_ms,
        ):
            raise AssertionError(f"WIRING.md mismatch for ID {eid}")
        seen_wiring.add(eid)
    if seen_wiring != set(expected_boat.keys()):
        raise AssertionError("WIRING.md ID set mismatch")

    # 3. ESP32_LORA_SETUP.md (22 Remote codes)
    esp32_text = DOC_ESP32.read_text(encoding="utf-8")
    esp32_rows = _extract_markdown_table_rows(
        esp32_text, "### Shore Remote Error Codes Summary (22 Codes)"
    )
    expected_remote = {d.err_id: d for d in defs if d.board in ("Remote", "Both")}
    if len(esp32_rows) != len(expected_remote):
        raise AssertionError(
            f"ESP32_LORA_SETUP.md: expected {len(expected_remote)} rows, got {len(esp32_rows)}"
        )

    seen_esp32: set[int] = set()
    for cols in esp32_rows:
        eid = int(cols[0])
        ename = _norm_code(cols[1])
        pattern = _norm_code(cols[2])
        prio = _parse_prio(cols[3])
        hold_ms = _parse_type_hold(cols[4])
        d = expected_remote[eid]
        if (ename, pattern, prio, hold_ms) != (
            d.enum_name,
            d.pattern,
            d.prio,
            d.default_hold_ms,
        ):
            raise AssertionError(f"ESP32_LORA_SETUP.md mismatch for ID {eid}")
        seen_esp32.add(eid)
    if seen_esp32 != set(expected_remote.keys()):
        raise AssertionError("ESP32_LORA_SETUP.md ID set mismatch")

    print("[OK] Documentation 1:1 sync verified (LED_ERROR_CODES.md [34], WIRING.md [25], ESP32_LORA_SETUP.md [22]).")


def check_callsite_wiring(defs: list[ErrorDef]) -> None:
    if not BOAT_INO.is_file():
        raise AssertionError(f"Missing {BOAT_INO}")
    if not REMOTE_INO.is_file():
        raise AssertionError(f"Missing {REMOTE_INO}")

    boat_src = BOAT_INO.read_text(encoding="utf-8")
    remote_src = REMOTE_INO.read_text(encoding="utf-8")

    boat_expected = [d.enum_name for d in defs if d.board in ("Boat", "Both")]
    remote_expected = [d.enum_name for d in defs if d.board in ("Remote", "Both")]

    missing_boat = [
        name for name in boat_expected if not re.search(rf"\b{name}\b", boat_src)
    ]
    if missing_boat:
        raise AssertionError(f"SWAMN_Boat_Nano33BLE.ino missing error callsites: {missing_boat}")

    missing_remote = [
        name for name in remote_expected if not re.search(rf"\b{name}\b", remote_src)
    ]
    if missing_remote:
        raise AssertionError(f"SWAMN_Remote_ESP32.ino missing error callsites: {missing_remote}")

    for sym in ("SwamnErrorLedScheduler", "swamnApplyNanoRgbErrorLed", "swamnFeedParserWithErrors"):
        if sym not in boat_src:
            raise AssertionError(f"SWAMN_Boat_Nano33BLE.ino missing {sym}")

    for sym in ("SwamnErrorLedScheduler", "swamnApplyMonoErrorLed", "swamnFeedParserWithErrors"):
        if sym not in remote_src:
            raise AssertionError(f"SWAMN_Remote_ESP32.ino missing {sym}")

    print(f"[OK] Callsite wiring verified ({len(boat_expected)} Boat IDs in .ino, "
          f"{len(remote_expected)} Remote IDs in .ino).")


def run_cpp_unit_tests() -> None:
    if not CLANGXX.is_file():
        raise AssertionError(f"clang++ not found at {CLANGXX}")
    if not CPP_TEST.is_file():
        raise AssertionError(f"C++ test file missing: {CPP_TEST}")

    with tempfile.TemporaryDirectory(prefix="swamn_errled_test_") as tmpdir:
        exe_path = Path(tmpdir) / "test_swamn_error_led.exe"
        compile_cmd = [
            str(CLANGXX),
            "-std=c++14",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-static",
            f"-I{BOAT_DIR}",
            str(CPP_TEST),
            "-o",
            str(exe_path),
        ]
        res_compile = subprocess.run(
            compile_cmd, capture_output=True, text=True, check=False
        )
        if res_compile.returncode != 0:
            raise AssertionError(
                f"C++ unit test compile failed (rc={res_compile.returncode}):\n"
                f"{res_compile.stdout}\n{res_compile.stderr}"
            )

        res_run = subprocess.run(
            [str(exe_path)], capture_output=True, text=True, check=False
        )
        if res_run.returncode != 0:
            raise AssertionError(
                f"C++ unit test execution failed (rc={res_run.returncode}):\n"
                f"{res_run.stdout}\n{res_run.stderr}"
            )
        print(f"[OK] C++14 unit tests: {res_run.stdout.strip()}")


def main() -> int:
    failures: list[str] = []
    defs: list[ErrorDef] | None = None

    try:
        defs = check_header_parity_and_uniqueness()
    except AssertionError as exc:
        failures.append(str(exc))
        if BOAT_HDR.is_file():
            try:
                defs = [d for d in parse_error_header(BOAT_HDR) if d.err_id != 0]
            except Exception as inner_exc:
                failures.append(str(inner_exc))
    except Exception as exc:
        failures.append(f"Unexpected error in header check: {exc}")

    if defs is not None:
        for fn in (check_docs_sync, check_callsite_wiring):
            try:
                fn(defs)
            except AssertionError as exc:
                failures.append(str(exc))
            except Exception as exc:
                failures.append(f"Unexpected error in {fn.__name__}: {exc}")

    try:
        run_cpp_unit_tests()
    except AssertionError as exc:
        failures.append(str(exc))
    except Exception as exc:
        failures.append(f"Unexpected error in C++ unit tests: {exc}")

    if failures:
        for msg in failures:
            print(f"[FAIL] {msg}", file=sys.stderr)
        return 1

    print("ALL VERIFICATION CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
