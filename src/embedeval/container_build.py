"""L1/L2 for cases built by a case-supplied script inside a toolchain container.

Zephyr cases build with ``west build`` against a CMakeLists.txt at the case
root. Cases on Linux-host platforms (``linux_rt``, ``ros2_jazzy``) instead ship
a ``harness/`` directory holding everything around the generated file:

- ``harness/build.sh`` (required): compiles the workspace; exit 0 = L1 pass.
- ``harness/run.sh`` (optional): exercises the build against a mock robot or
  test driver and prints results; output is matched against
  ``checks/expected_output.txt``. No run.sh means L2 is skipped (pass).
- any support files the scripts need (CMakeLists.txt, package.xml, mock
  servers, fake driver headers).

The generated code is written to the platform's source path inside a copy of
``harness/``, and both scripts run with that copy as the working directory.

Build modes follow ``EMBEDEVAL_ENABLE_BUILD``: ``docker`` runs the scripts in
the platform's image with no network, ``local``/``1`` runs them on the host
(which must provide the same toolchain), anything else skips L1/L2.

Every container step carries ``timeout --signal=KILL`` *inside* the container:
subprocess's own timeout only kills the local ``docker run`` client and leaves
the container running (2026-09-09 OOM incident).
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from embedeval.models import CaseMetadata, CheckDetail, EvalPlatform, LayerResult

logger = logging.getLogger(__name__)

HARNESS_DIR = "harness"
BUILD_SCRIPT = "build.sh"
RUN_SCRIPT = "run.sh"
# Harness runs terminate on their own (unlike while(1) firmware), but a hung
# generated program must not stall the benchmark.
RUN_TIMEOUT = 60.0
# Extra time for the local `docker run` client so the in-container `timeout`
# fires first and the container exits (and is reaped by --rm).
_CLIENT_GRACE = 10.0


@dataclass(frozen=True)
class ContainerPlatform:
    """Toolchain image and generated-source location for one platform."""

    image_env: str
    default_image: str
    source_path: str


CONTAINER_PLATFORMS: dict[EvalPlatform, ContainerPlatform] = {
    EvalPlatform.LINUX_RT: ContainerPlatform(
        image_env="EMBEDEVAL_LINUX_RT_IMAGE",
        default_image="embedeval-linux-rt:latest",
        source_path="src/main.c",
    ),
    EvalPlatform.ROS2_JAZZY: ContainerPlatform(
        image_env="EMBEDEVAL_ROS2_IMAGE",
        default_image="embedeval-ros2-jazzy:latest",
        source_path="src/hardware.cpp",
    ),
}


def _load_meta(case_dir: Path) -> CaseMetadata | None:
    from embedeval.runner import load_case_metadata

    return load_case_metadata(case_dir)


def get_platform(case_dir: Path) -> ContainerPlatform | None:
    """Return the container platform spec for a case, or None."""
    meta = _load_meta(case_dir)
    if meta is None:
        return None
    return CONTAINER_PLATFORMS.get(meta.platform)


def is_container_case(case_dir: Path) -> bool:
    """True when the case is on a container platform and ships harness/build.sh."""
    return (
        get_platform(case_dir) is not None
        and (case_dir / HARNESS_DIR / BUILD_SCRIPT).is_file()
    )


def get_image(spec: ContainerPlatform) -> str:
    """Image for a platform, overridable via its environment variable."""
    return os.environ.get(spec.image_env) or spec.default_image


def prepare_workspace(case_dir: Path, generated_code: str) -> Path:
    """Copy harness/ to a temp dir and write the generated code into it.

    Raises ValueError for a case that is not a container case, so a caller
    cannot silently build an empty workspace.
    """
    spec = get_platform(case_dir)
    harness = case_dir / HARNESS_DIR
    if spec is None or not (harness / BUILD_SCRIPT).is_file():
        raise ValueError(f"{case_dir.name} is not a container-built case")

    workspace = Path(tempfile.mkdtemp(prefix="embedeval_ctr_"))
    shutil.copytree(harness, workspace, dirs_exist_ok=True)
    source = workspace / spec.source_path
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(generated_code, encoding="utf-8")
    return workspace


def _command(
    spec: ContainerPlatform, workspace: Path, script: str, limit: float, mode: str
) -> tuple[list[str], str | None]:
    """Build the command line for running *script* under *mode*.

    Returns (argv, cwd). In docker mode the workspace is bind-mounted at
    /workspace and the container gets no network: harness mocks listen on
    localhost inside the same container.
    """
    inner = ["timeout", "--signal=KILL", str(int(limit)), "bash", script]
    if mode == "docker":
        return (
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--entrypoint",
                "",
                "-v",
                f"{workspace}:/workspace",
                "-w",
                "/workspace",
                get_image(spec),
                *inner,
            ],
            None,
        )
    return inner, str(workspace)


def _run(
    argv: list[str], cwd: str | None, limit: float
) -> tuple[int | None, str, float]:
    """Run argv; return (returncode or None on client timeout, output, seconds)."""
    start = time.monotonic()
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=limit + _CLIENT_GRACE,
            cwd=cwd,
        )
        return proc.returncode, proc.stdout + proc.stderr, time.monotonic() - start
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode(errors="replace")
        if isinstance(err, bytes):
            err = err.decode(errors="replace")
        return None, out + err, time.monotonic() - start


def _was_killed(code: int | None) -> bool:
    """True when the step hit its time limit.

    `timeout` exits 124 (or 137 for KILL); with --signal=KILL it also signals
    its own process group, so the local client can see -9 instead.
    """
    return code is None or code in (124, 137) or code < 0


def _skip(layer: int, name: str, check: str, reason: str) -> LayerResult:
    return LayerResult(
        layer=layer,
        name=name,
        passed=True,
        details=[
            CheckDetail(
                check_name=check,
                passed=True,
                expected="container build/run",
                actual=f"skipped ({reason})",
                check_type="environment",
            )
        ],
        error=None,
        duration_seconds=0.0,
    )


def run_compile(
    case_dir: Path, workspace: Path | None, timeout: float, mode: str
) -> LayerResult:
    """Layer 1: run harness/build.sh for a container-built case."""
    spec = get_platform(case_dir)
    if spec is None:
        raise ValueError(f"{case_dir.name} is not a container-built case")
    if mode == "skip":
        return _skip(1, "compile_gate", "build_env", "build not enabled")
    if workspace is None:
        return _skip(1, "compile_gate", "build_env", "no workspace prepared")

    argv, cwd = _command(spec, workspace, BUILD_SCRIPT, timeout, mode)
    code, output, elapsed = _run(argv, cwd, timeout)
    passed = code == 0
    if _was_killed(code):
        actual = f"timed out after {timeout:.0f}s"
    else:
        actual = f"exit code {code}"
    return LayerResult(
        layer=1,
        name="compile_gate",
        passed=passed,
        details=[
            CheckDetail(
                check_name="container_build",
                passed=passed,
                expected="build.sh exit code 0",
                actual=actual,
                check_type="compile",
            )
        ],
        error=output[-4000:] if not passed else None,
        duration_seconds=elapsed,
    )


def expected_output_detail(case_dir: Path, output: str) -> CheckDetail | None:
    """Match output against checks/expected_output.txt keywords, if present."""
    expected_file = case_dir / "checks" / "expected_output.txt"
    if not expected_file.is_file():
        return None
    keywords = [
        line.strip()
        for line in expected_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    missing = [kw for kw in keywords if kw not in output]
    return CheckDetail(
        check_name="output_validation",
        passed=not missing,
        expected=f"Keywords: {keywords}",
        actual="all found" if not missing else f"Missing: {missing}",
        check_type="runtime",
    )


def run_runtime(case_dir: Path, workspace: Path | None, mode: str) -> LayerResult:
    """Layer 2: run harness/run.sh after a successful build.

    Unlike Zephyr firmware, harness programs exit on their own, so a non-zero
    exit or a kill by the timeout is a failure here, not a normal stop.
    """
    spec = get_platform(case_dir)
    if spec is None:
        raise ValueError(f"{case_dir.name} is not a container-built case")
    if not (case_dir / HARNESS_DIR / RUN_SCRIPT).is_file():
        return _skip(2, "runtime_execution", "runtime_skip", "case has no run.sh")
    if mode == "skip":
        return _skip(2, "runtime_execution", "build_env", "build not enabled")
    if workspace is None:
        return _skip(2, "runtime_execution", "build_env", "no workspace prepared")

    argv, cwd = _command(spec, workspace, RUN_SCRIPT, RUN_TIMEOUT, mode)
    code, output, elapsed = _run(argv, cwd, RUN_TIMEOUT)
    exited_ok = code == 0
    if _was_killed(code):
        actual = f"killed after {RUN_TIMEOUT:.0f}s timeout"
    else:
        actual = f"exit code {code}"
    details = [
        CheckDetail(
            check_name="runtime_exit",
            passed=exited_ok,
            expected="run.sh exit code 0",
            actual=actual,
            check_type="runtime",
        )
    ]
    output_detail = expected_output_detail(case_dir, output)
    if output_detail is not None:
        details.append(output_detail)
    passed = all(d.passed for d in details)
    return LayerResult(
        layer=2,
        name="runtime_execution",
        passed=passed,
        details=details,
        error=output[-4000:] if not passed else None,
        duration_seconds=elapsed,
    )
