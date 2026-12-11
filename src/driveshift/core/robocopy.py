"""Run robocopy and turn its per-file output into progress callbacks."""

from __future__ import annotations

import subprocess
import threading
from typing import Callable

from .fsutil import Cancelled
from .winapi import CREATE_NO_WINDOW, oem_codepage

# Exit codes 0-7 are success variants; 8 and above mean at least one failure.
ROBOCOPY_FAILURE = 8


def build_args(src: str, dst: str, *, mirror: bool = False, merge_keep_newer: bool = False,
               threads: int = 8) -> list[str]:
    args = [
        "robocopy", src, dst,
        "/MIR" if mirror else "/E",
        "/COPY:DAT", "/DCOPY:DAT",
        "/SJ", "/SL",          # copy junctions/symlinks as links, never follow them
        "/R:2", "/W:1",
        "/NP", "/NDL", "/NJH", "/NJS", "/BYTES", "/FP",
    ]
    if merge_keep_newer:
        args.append("/XO")  # do not overwrite newer files already at the target
    if threads and threads > 1:
        args.append(f"/MT:{int(threads)}")
    return args


def run(src: str, dst: str, *, mirror: bool = False, merge_keep_newer: bool = False,
        threads: int = 8,
        on_file: Callable[[int, str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        cancel: Callable[[], bool] | None = None) -> int:
    """Copy *src* to *dst*. Returns robocopy's exit code. Raises Cancelled."""
    args = build_args(src, dst, mirror=mirror, merge_keep_newer=merge_keep_newer, threads=threads)
    proc = subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=CREATE_NO_WINDOW)
    encoding = oem_codepage()
    cancelled = threading.Event()

    def watchdog() -> None:
        while proc.poll() is None:
            if cancel and cancel():
                cancelled.set()
                proc.kill()
                return
            cancelled.wait(0.25)

    threading.Thread(target=watchdog, daemon=True).start()
    assert proc.stdout is not None
    error_context = 0
    for raw in proc.stdout:
        line = raw.decode(encoding, "replace").rstrip("\r\n")
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("\t") if p.strip()]
        if "ERROR" in line and "(0x" in line:
            error_context = 2
            if on_error:
                on_error(line.strip())
            continue
        if error_context:
            error_context -= 1
            if on_error:
                on_error(line.strip())
            continue
        if len(parts) >= 2 and parts[-2].isdigit():
            if on_file:
                on_file(int(parts[-2]), parts[-1])
    proc.wait()
    if cancelled.is_set():
        raise Cancelled()
    return proc.returncode
