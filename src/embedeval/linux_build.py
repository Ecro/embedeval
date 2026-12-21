"""Build or verify embedded-linux answers for real (L1).

Until 2026-12-22 the kernel-module, userspace, eBPF, udev and systemd cases
had no build step: L1 auto-passed and regex checks were the whole grade, so
an answer calling a function the kernel does not have scored as correct.
``linux-driver-016``'s own reference did (``reset_control_get()``), and
every model "passed" that case. Answers now go through
``embedeval-linux`` (``docker/linux``):

* ``module``: out-of-tree kernel module, compiled against the named
  release's headers and resolved against its ``Module.symvers`` (modpost).
* ``userspace``: C program linked with libgpiod v2 and libsystemd.
* ``bpf``: libbpf CO-RE program, ``clang -target bpf``.
* ``udev`` / ``systemd-service``: judged by ``udevadm verify`` /
  ``systemd-analyze verify``.

Nothing is run: these cases stay compile-only. The kernel release a module
is judged on must be named in the case's prompt.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_IMAGE = "embedeval-linux:latest"


def image() -> str:
    """Docker image used for embedded-linux builds."""
    return os.environ.get("EMBEDEVAL_LINUX_IMAGE", DEFAULT_IMAGE)


def build_command(
    workdir: Path, kind: str, kernel: str | None, timeout: float
) -> list[str]:
    """``linux-build`` on ``workdir/main.c``, stopped from inside on timeout.

    The answer is mounted read-only and built under the container's /tmp, so
    nothing is left on the host; no network is needed or given.
    """
    cmd = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "-v",
        f"{workdir}:/work:ro",
        image(),
        "timeout",
        "--signal=KILL",
        str(int(timeout)),
        "linux-build",
        kind,
    ]
    if kernel is not None:
        cmd.append(kernel)
    return cmd
