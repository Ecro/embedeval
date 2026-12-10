"""ESP-IDF build (L1) and QEMU run (L2) for ESP-IDF cases.

Until 2026-12 ESP-IDF cases never compiled: L1 needed ``IDF_PATH`` on the
host, which no benchmark run had, so every answer auto-passed L1 and L2 —
the held-out grader audit measured ESP-IDF as the least sensitive SDK (34%
of unseen requirement violations caught). Builds now run in Espressif's own
image, like Zephyr builds do in ``embedeval-zephyr``: the host writes a
throwaway project (top-level ``CMakeLists.txt``, ``main/`` with the answer,
and the case's ``sdkconfig.defaults``/``partitions.csv`` if any) and the
container runs ``idf.py build``. The same image ships Espressif's QEMU, so a
case whose reference really runs in the emulator also gets L2.

Version and chip are part of the prompt (see ``runner._target_line``):
answers are graded against exactly this SDK, the way Zephyr cases are
pinned to the image's Zephyr release.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

DEFAULT_IMAGE = "espressif/idf:v5.4.1"
# What prompts state; must match DEFAULT_IMAGE's minor release.
ESP_IDF_VERSION = "v5.4"
DEFAULT_TARGET = "esp32"
# Named Docker volume shared by every build. ccache turns a ~20 s cold
# ESP-IDF build into a few seconds once the SDK objects are cached.
CCACHE_VOLUME = "embedeval-idf-ccache"
# Seconds the firmware runs under QEMU. Boot alone takes ~3 s of guest time.
QEMU_SECONDS = 20

# Strings ESP-IDF prints when the firmware dies. A panic does not end QEMU —
# the default panic handler reboots the chip and the app starts over — so
# the exit code cannot tell a crash from a clean run.
PANIC_MARKERS: tuple[str, ...] = (
    "Guru Meditation Error",
    "abort() was called",
    "assert failed:",
    "Stack canary watchpoint triggered",
    "CORRUPT HEAP",
    "***ERROR*** A stack overflow in task",
    "ESP_ERROR_CHECK failed",
)

_TOP_CMAKE = (
    "cmake_minimum_required(VERSION 3.16)\n"
    "include($ENV{IDF_PATH}/tools/cmake/project.cmake)\n"
    "project(app)\n"
)
# No REQUIRES: the main component then depends on every component in the
# SDK, so an answer may include any ESP-IDF header without project edits.
_MAIN_CMAKE = 'idf_component_register(SRCS "main.c" INCLUDE_DIRS ".")\n'
# Case files copied into the project root when present.
CASE_PROJECT_FILES = ("sdkconfig.defaults", "partitions.csv")


def image() -> str:
    """Docker image used for ESP-IDF builds and QEMU runs."""
    return os.environ.get("EMBEDEVAL_ESP_IDF_IMAGE", DEFAULT_IMAGE)


def target_for(build_board: str | None) -> str:
    """IDF target chip for a case: its ``build_board``, else ``esp32``."""
    return build_board or DEFAULT_TARGET


def prepare_project(case_dir: Path, generated_code: str) -> Path:
    """Write a throwaway ESP-IDF project holding ``generated_code``.

    The case directory itself is never written to. The caller removes the
    returned directory (its ``build/`` is root-owned after a Docker build).
    """
    project = Path(tempfile.mkdtemp(prefix="embedeval_idf_"))
    (project / "main").mkdir()
    (project / "CMakeLists.txt").write_text(_TOP_CMAKE, encoding="utf-8")
    (project / "main" / "CMakeLists.txt").write_text(_MAIN_CMAKE, encoding="utf-8")
    (project / "main" / "main.c").write_text(generated_code, encoding="utf-8")
    for name in CASE_PROJECT_FILES:
        src = case_dir / name
        if src.is_file():
            shutil.copy2(src, project / name)
    return project


def _docker_prefix(project: Path) -> list[str]:
    return [
        "docker",
        "run",
        "--rm",
        "-v",
        f"{project}:/project",
        "-w",
        "/project",
        "-v",
        f"{CCACHE_VOLUME}:/root/.ccache",
        image(),
    ]


def build_command(project: Path, target: str, timeout: float) -> list[str]:
    """``idf.py build`` in the container, stopped from inside on timeout.

    The in-container ``timeout`` matters: killing the local ``docker run``
    client leaves the container running (see the 2026-09-09 L2 leak).
    """
    return [
        *_docker_prefix(project),
        "timeout",
        "--signal=KILL",
        str(int(timeout)),
        "idf.py",
        f"-DIDF_TARGET={target}",
        "build",
    ]


def qemu_command(project: Path, seconds: int = QEMU_SECONDS) -> list[str]:
    """Run the built firmware under Espressif QEMU for ``seconds``.

    ``idf.py qemu`` merges the flash image, writes default eFuses, disables
    the timer-group watchdog and attaches the UART to stdout.
    """
    return [
        *_docker_prefix(project),
        "timeout",
        "--signal=KILL",
        str(seconds),
        "idf.py",
        "qemu",
    ]


def find_panic(log: str) -> str | None:
    """First panic marker in ``log``, or None when the firmware did not die."""
    for marker in PANIC_MARKERS:
        if marker in log:
            return marker
    return None


def app_output(log: str) -> str:
    """The part of a QEMU log printed after ``app_main()`` was entered.

    Bootloader and startup lines come first; keyword matching against them
    would credit an answer for text the SDK printed.
    """
    marker = "Calling app_main()"
    idx = log.find(marker)
    return log[idx + len(marker) :] if idx >= 0 else ""
