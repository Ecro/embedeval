"""EmbedEval 5-layer evaluation engine."""

import importlib.util
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType
from typing import Any

from embedeval import esp_idf, linux_build, stm32
from embedeval.devicetree_check import judge_devicetree, parse_devicetree_log
from embedeval.kconfig_check import (
    MCUBOOT_APP_DIR,
    KconfigDiagnostics,
    judge,
    parse_diagnostics,
)
from embedeval.models import (
    CaseCategory,
    CaseMetadata,
    CheckDetail,
    DevicetreeCheckSpec,
    EvalResult,
    KconfigCheckSpec,
    LayerResult,
    LinuxCheckSpec,
    TaskFormat,
    TokenUsage,
    VerificationLevel,
)
from embedeval.ztest_harness import (
    has_hidden_tests,
    install_harness,
    judge_ztest,
    parse_ztest_log,
)

logger = logging.getLogger(__name__)

LAYER_NAMES: dict[int, str] = {
    0: "static_analysis",
    1: "compile_gate",
    2: "runtime_execution",
    3: "static_heuristic",
    4: "test_quality_proof",
}

DEFAULT_TIMEOUT = 300.0
# Embedded firmware runs forever (while(1) + k_sleep). L2 captures output
# for a short window, then kills the process and validates what was printed.
RUNTIME_TIMEOUT = 10.0
# Printed by Zephyr's z_fatal_error() on every architecture.
FATAL_ERROR_MARKER = ">>> ZEPHYR FATAL ERROR"


def _extract_build_errors(stdout: str, stderr: str) -> str:
    """Extract meaningful error lines from build output.

    Build logs can be very long. Instead of blindly truncating the tail,
    extract lines containing 'error:' or 'fatal error:' which carry the
    actual compiler diagnostics, then append the tail for context.
    """
    combined = stdout + "\n" + stderr
    lines = combined.splitlines()

    error_lines = [
        line
        for line in lines
        if any(
            marker in line.lower()
            for marker in (
                "error:",
                "fatal error:",
                "undefined reference",
                "no such file",
                "undeclared",
                "linker command failed",
            )
        )
    ]

    if error_lines:
        # Error lines first (most valuable), then tail for context
        error_section = "\n".join(error_lines[:30])
        tail_section = "\n".join(lines[-10:])
        return f"{error_section}\n\n--- build tail ---\n{tail_section}"

    # No recognizable error lines — fall back to tail
    return "\n".join(lines[-40:])


def evaluate(
    case_dir: Path,
    generated_code: str,
    model: str = "unknown",
    attempt: int = 1,
    timeout: float = DEFAULT_TIMEOUT,
    token_usage: TokenUsage | None = None,
    cost_usd: float = 0.0,
    category: "CaseCategory | None" = None,
) -> EvalResult:
    """Run the 5-layer evaluation pipeline on generated code.

    Args:
        case_dir: Path to the case directory containing checks/.
        generated_code: The LLM-generated code to evaluate.
        model: Model identifier for result tracking.
        attempt: Attempt number for this evaluation.
        timeout: Timeout in seconds for subprocess calls.
        token_usage: Token usage from the LLM call.
        cost_usd: Cost of the LLM call.

    Returns:
        EvalResult with per-layer pass/fail results.
    """
    start = time.monotonic()
    layers: list[LayerResult] = []
    failed_at_layer: int | None = None
    effective_token_usage = token_usage or TokenUsage(
        input_tokens=0, output_tokens=0, total_tokens=0
    )

    # Shared build directory: created once, used by L1 (compile) and L2 (runtime),
    # cleaned up after all layers complete.
    build_dir: Path | None = None
    build_image: str | None = None
    if _is_esp_idf_case(case_dir):
        if _esp_idf_env_available():
            build_dir = esp_idf.prepare_project(case_dir, generated_code)
            build_image = esp_idf.image()
    elif (
        _get_build_mode() != "skip"
        and (case_dir / "CMakeLists.txt").is_file()
        and not _is_l1_skipped(case_dir)
        and not _is_fragment_case(case_dir)
    ):
        build_dir = _prepare_build_dir(case_dir, generated_code)

    try:
        for layer_num in range(5):
            layer_name = LAYER_NAMES[layer_num]

            if failed_at_layer is not None:
                logger.info(
                    "Skipping layer %d (%s) due to failure at layer %d",
                    layer_num,
                    layer_name,
                    failed_at_layer,
                )
                layers.append(
                    LayerResult(
                        layer=layer_num,
                        name=layer_name,
                        passed=False,
                        details=[],
                        error=f"Skipped: layer {failed_at_layer} failed",
                        duration_seconds=0.0,
                    )
                )
                continue

            layer_start = time.monotonic()
            layer_result = _run_layer(
                layer_num=layer_num,
                layer_name=layer_name,
                case_dir=case_dir,
                generated_code=generated_code,
                timeout=timeout,
                build_dir=build_dir,
            )
            # Calculate weighted score for the layer
            details = layer_result.details
            total_weight = sum(d.weight for d in details)
            earned_weight = sum(d.weight for d in details if d.passed)
            layer_score = earned_weight / total_weight if total_weight > 0 else 1.0

            layer_result = LayerResult(
                layer=layer_num,
                name=layer_name,
                passed=layer_result.passed,
                details=details,
                error=layer_result.error,
                duration_seconds=time.monotonic() - layer_start,
                score=layer_score,
            )
            layers.append(layer_result)

            if not layer_result.passed and layer_num < 4:
                # L4 (mutation meta-verification) failures don't cascade or
                # affect overall pass/fail — they test benchmark quality, not
                # LLM quality.
                failed_at_layer = layer_num
                logger.info("Layer %d (%s) failed", layer_num, layer_name)

    finally:
        if build_dir is not None:
            _remove_build_dir(build_dir, image=build_image)

    elapsed = time.monotonic() - start
    all_passed = failed_at_layer is None

    scored_layers = [ly for ly in layers if ly.details and ly.layer != 4]
    total_score = (
        sum(ly.score for ly in scored_layers) / len(scored_layers)
        if scored_layers
        else 1.0
    )

    return EvalResult(
        case_id=case_dir.name,
        category=category,
        model=model,
        attempt=attempt,
        generated_code=generated_code,
        layers=layers,
        failed_at_layer=failed_at_layer,
        passed=all_passed,
        total_score=total_score,
        duration_seconds=elapsed,
        token_usage=effective_token_usage,
        cost_usd=cost_usd,
        verification_level=_verification_level_or_none(case_dir),
        task_format=_task_format_or_none(case_dir),
    )


def _verification_level_or_none(case_dir: Path) -> VerificationLevel | None:
    """Classify the case for the result record; never fail an evaluation on it."""
    from embedeval.verification import classify_case

    try:
        return classify_case(case_dir)
    except Exception:  # noqa: BLE001 — metadata problems surface elsewhere
        logger.warning("Could not classify verification level for %s", case_dir)
        return None


def _task_format_or_none(case_dir: Path) -> TaskFormat | None:
    """The case's task format for the result record (None without metadata)."""
    meta = _load_case_meta(case_dir)
    return meta.task_format if meta is not None else None


def _run_layer(
    layer_num: int,
    layer_name: str,
    case_dir: Path,
    generated_code: str,
    timeout: float,
    build_dir: Path | None = None,
) -> LayerResult:
    """Execute a single evaluation layer."""
    if layer_num == 0:
        return _run_static_checks(case_dir, generated_code)
    elif layer_num == 1:
        return _run_compile_gate(case_dir, generated_code, timeout, build_dir)
    elif layer_num == 2:
        if _is_esp_idf_case(case_dir):
            return _run_runtime_esp_idf(case_dir, build_dir)
        if _is_stm32_case(case_dir):
            return _runtime_skipped("skipped (STM32 runtime not configured)")
        return _run_runtime(case_dir, generated_code, timeout, build_dir)
    elif layer_num == 3:
        return _run_behavioral(case_dir, generated_code)
    elif layer_num == 4:
        return _run_mutant_checks(case_dir, generated_code)
    else:
        return LayerResult(
            layer=layer_num,
            name=layer_name,
            passed=False,
            details=[],
            error=f"Unknown layer: {layer_num}",
            duration_seconds=0.0,
        )


def _run_static_checks(case_dir: Path, generated_code: str) -> LayerResult:
    """Layer 0: Static analysis checks from case checks/static.py."""
    checks_module = _load_check_module(case_dir, "static")
    if checks_module is None:
        return LayerResult(
            layer=0,
            name="static_analysis",
            passed=True,
            details=[],
            error=None,
            duration_seconds=0.0,
        )

    return _execute_check_module(
        checks_module, generated_code, layer=0, name="static_analysis"
    )


def _run_compile_gate(
    case_dir: Path,
    generated_code: str,
    timeout: float,
    build_dir: Path | None = None,
) -> LayerResult:
    """Layer 1: Compile gate — dispatches to ESP-IDF, STM32, or Zephyr path."""
    if _is_esp_idf_case(case_dir):
        return _run_compile_esp_idf(case_dir, generated_code, timeout, build_dir)

    if _is_stm32_case(case_dir):
        return _run_compile_stm32(case_dir, generated_code, timeout)

    build_mode = _get_build_mode()

    # Cases with l1_skip: reference solution doesn't compile for target board
    if _is_l1_skipped(case_dir):
        logger.info(
            "l1_skip set in %s, skipping compile gate (pass)",
            case_dir.name,
        )
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=True,
            details=[
                CheckDetail(
                    check_name="build_env",
                    passed=True,
                    expected="l1_skip not set",
                    actual=(
                        "skipped (l1_skip: reference does not compile for target board)"
                    ),
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    kconfig_spec = _kconfig_spec(case_dir)
    if kconfig_spec is not None:
        return _run_kconfig_gate(generated_code, kconfig_spec, timeout, build_mode)
    devicetree_spec = _devicetree_spec(case_dir)
    if devicetree_spec is not None:
        return _run_devicetree_gate(
            generated_code, devicetree_spec, timeout, build_mode
        )

    linux_spec = _linux_spec(case_dir)
    if linux_spec is not None:
        return _run_linux_gate(generated_code, linux_spec, timeout, build_mode)

    # Cases without CMakeLists.txt are not compilable (kconfig, device-tree, etc.)
    if not (case_dir / "CMakeLists.txt").is_file():
        logger.info(
            "No CMakeLists.txt in %s, skipping compile gate (pass)",
            case_dir.name,
        )
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=True,
            details=[
                CheckDetail(
                    check_name="build_env",
                    passed=True,
                    expected="CMakeLists.txt present",
                    actual="skipped (not a compilable case)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    if build_mode == "skip":
        logger.info("Build disabled, skipping compile gate (pass)")
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=True,
            details=[
                CheckDetail(
                    check_name="build_env",
                    passed=True,
                    expected="EMBEDEVAL_ENABLE_BUILD set",
                    actual="skipped (build not enabled)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    if build_mode == "docker":
        return _run_compile_docker(case_dir, generated_code, timeout, build_dir)

    return _run_compile_local(case_dir, generated_code, timeout, build_dir)


def _alias_native_sim_overlay(boards_dir: Path, board: str) -> None:
    """Make a case's native_sim overlay visible to a qualified native_sim board.

    Zephyr resolves board overlays as `boards/<board with / as _>.overlay`, so a
    case shipping `boards/native_sim.overlay` gets no overlay at all once
    EMBEDEVAL_NATIVE_SIM_BOARD remaps the board to native_sim/native/64: the DT
    nodes the case relies on (dma0, wdt, sensors) vanish and L1 fails on
    undeclared device ordinals instead of on the generated code.
    """
    if not board.startswith("native_sim/"):
        return
    source = boards_dir / "native_sim.overlay"
    alias = boards_dir / f"{board.replace('/', '_')}.overlay"
    if source.is_file() and not alias.exists():
        shutil.copy2(source, alias)


def _remove_build_dir(build_dir: Path, image: str | None = None) -> None:
    """Delete a build directory, including files a Docker build left as root.

    `west build` inside the container writes ``build/`` as root, so a plain
    ``shutil.rmtree(..., ignore_errors=True)`` silently left every tree
    behind. On 2026-12-06 ~600 of them (13 MB each) filled the 7.7 GB /tmp
    tmpfs mid-rescore; from then on every build failed L1 with "No space
    left on device", which reads as a model compile error. Whatever rmtree
    cannot delete is removed from inside a container; residue is logged.
    ``image`` is the image whose build wrote the tree (default: Zephyr's).
    """
    shutil.rmtree(build_dir, ignore_errors=True)
    if not build_dir.exists():
        return
    try:
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--entrypoint",
                "sh",
                "-v",
                f"{build_dir}:/workspace",
                image or _get_docker_image(),
                "-c",
                "rm -rf /workspace/* /workspace/.[!.]* /workspace/..?*",
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("Could not clean %s through Docker: %s", build_dir, exc)
    shutil.rmtree(build_dir, ignore_errors=True)
    if build_dir.exists():
        logger.warning(
            "Build directory %s could not be removed; /tmp may fill up", build_dir
        )


def _prepare_build_dir(case_dir: Path, generated_code: str) -> Path:
    """Prepare a temporary build directory with case files + generated code.

    Copies CMakeLists.txt, prj.conf and overlay files from the case directory
    and the .c/.h files of its context/ into src/, then writes generated_code
    to src/main.c. Returns the tmpdir path.
    The caller is responsible for cleanup (use as context manager or explicit delete).
    """
    tmpdir = Path(tempfile.mkdtemp(prefix="embedeval_build_"))

    # Copy build system files
    for name in ("CMakeLists.txt", "prj.conf"):
        src = case_dir / name
        if src.is_file():
            shutil.copy2(src, tmpdir / name)

    # Copy overlay files (*.overlay, *.conf, boards/)
    for pattern in ("*.overlay", "*.conf"):
        for f in case_dir.glob(pattern):
            if f.name not in ("prj.conf",):  # already copied
                shutil.copy2(f, tmpdir / f.name)
    boards_dir = case_dir / "boards"
    if boards_dir.is_dir():
        shutil.copytree(boards_dir, tmpdir / "boards")
        _alias_native_sim_overlay(tmpdir / "boards", _get_build_board(case_dir))

    # The project's other files (shown to the model as context): an
    # ``extend`` case's headers and modules build next to the answer. A
    # ``context/main.c`` (the file a ``fix`` case asks to repair) is replaced
    # by the answer below.
    src_dir = tmpdir / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    context_dir = case_dir / "context"
    if context_dir.is_dir():
        for f in context_dir.iterdir():
            if f.is_file() and f.suffix in (".c", ".h"):
                shutil.copy2(f, src_dir / f.name)

    # Write generated code
    (src_dir / "main.c").write_text(generated_code, encoding="utf-8")

    if has_hidden_tests(case_dir) and (tmpdir / "CMakeLists.txt").is_file():
        install_harness(case_dir, tmpdir)

    if _memory_checked(case_dir) and (tmpdir / "prj.conf").is_file():
        with (tmpdir / "prj.conf").open("a", encoding="utf-8") as fh:
            fh.write("\n# --- embedeval memory check ---\nCONFIG_ASAN=y\n")

    return tmpdir


def _memory_checked(case_dir: Path) -> bool:
    """Whether the answer is built with AddressSanitizer and run.

    On native_sim an off-by-one write usually lands in a neighbouring
    variable, and the run, hidden tests included, passes. UBSan stays off: it
    also reports constructs firmware relies on, such as ``1 << 31``.
    ``EMBEDEVAL_ASAN=0`` turns the check off on a host without libasan.
    """
    if os.environ.get("EMBEDEVAL_ASAN") == "0":
        return False
    meta = _load_case_meta(case_dir)
    if meta is None or not meta.memory_check or meta.l1_skip or meta.l2_skip:
        return False
    return _is_native_sim_board(_get_build_board(case_dir))


# `docker run`'s own exit codes: daemon/image error, command not executable,
# command not found. The container never judged the answer.
_DOCKER_FAILED = (125, 126, 127)

# "SUMMARY: AddressSanitizer: global-buffer-overflow /workspace/src/main.c:127 in f"
_ASAN_SUMMARY_RE = re.compile(r"SUMMARY: AddressSanitizer: (.+)")

_STUB_CMAKELISTS = (
    "cmake_minimum_required(VERSION 3.20.0)\n"
    "find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})\n"
    "project(fragment_stub)\n"
    "target_sources(app PRIVATE src/main.c)\n"
)


def _kconfig_spec(case_dir: Path) -> KconfigCheckSpec | None:
    """The case's ``kconfig_check`` spec, or None for ordinary cases."""
    meta = _load_case_meta(case_dir)
    return meta.kconfig_check if meta is not None else None


def _devicetree_spec(case_dir: Path) -> DevicetreeCheckSpec | None:
    """The case's ``devicetree_check`` spec, or None for ordinary cases."""
    meta = _load_case_meta(case_dir)
    return meta.devicetree_check if meta is not None else None


def _linux_spec(case_dir: Path) -> LinuxCheckSpec | None:
    """The case's ``linux_check`` spec, or None for ordinary cases."""
    meta = _load_case_meta(case_dir)
    return meta.linux_check if meta is not None else None


def _is_fragment_case(case_dir: Path) -> bool:
    """The output is a Kconfig fragment or devicetree overlay, not a program."""
    return _kconfig_spec(case_dir) is not None or _devicetree_spec(case_dir) is not None


def _fragment_env_skipped(kind: str, build_mode: str) -> LayerResult:
    """L1 result when a fragment check cannot run without Docker."""
    return LayerResult(
        layer=1,
        name="compile_gate",
        passed=True,
        details=[
            CheckDetail(
                check_name="build_env",
                passed=True,
                expected="EMBEDEVAL_ENABLE_BUILD=docker",
                actual=f"skipped ({kind} check needs docker; mode {build_mode})",
                check_type="environment",
            )
        ],
        error=None,
        duration_seconds=0.0,
    )


def _make_stub_workspace(prefix: str) -> Path:
    """A minimal Zephyr application to configure fragments against."""
    workspace = Path(tempfile.mkdtemp(prefix=prefix))
    (workspace / "src").mkdir()
    (workspace / "CMakeLists.txt").write_text(_STUB_CMAKELISTS)
    (workspace / "src" / "main.c").write_text("int main(void) { return 0; }\n")
    return workspace


def _configure_fragment_docker(
    workspace: Path, board: str, app_dir: str, extra_args: list[str], timeout: float
) -> str:
    """``west build --cmake-only`` inside the image; returns the combined log.

    The workspace is mounted read-only and the build tree lives in the
    container's own /tmp, so nothing root-owned is left on the host.
    """
    cmd = [
        "docker",
        "run",
        "--rm",
        "--entrypoint",
        "",
        "-v",
        f"{workspace}:/workspace:ro",
        "-w",
        "/tmp",
        _get_docker_image(),
        "west",
        "build",
        "--cmake-only",
        "-p",
        "always",
        "-b",
        board,
        "-d",
        "/tmp/kconfig_build",
        app_dir,
    ]
    if extra_args:
        cmd += ["--", *extra_args]
    result = subprocess.run(
        cmd, capture_output=True, text=True, errors="replace", timeout=timeout
    )
    return (result.stdout or "") + "\n" + (result.stderr or "")


def _run_kconfig_gate(
    generated_code: str,
    spec: KconfigCheckSpec,
    timeout: float,
    build_mode: str,
) -> LayerResult:
    """Layer 1 for Kconfig-fragment cases: let Zephyr's Kconfig judge the output.

    Configures a stub application with the fragment as ``prj.conf`` (and, for
    MCUboot cases, MCUboot itself with the fragment as ``EXTRA_CONF_FILE``),
    then applies :func:`embedeval.kconfig_check.judge`.
    """
    if build_mode != "docker":
        return _fragment_env_skipped("Kconfig", build_mode)

    start = time.monotonic()
    workspace = _make_stub_workspace("embedeval_kconfig_")
    try:
        (workspace / "prj.conf").write_text(generated_code)
        (workspace / "frag.conf").write_text(generated_code)

        app_diag = parse_diagnostics(
            _configure_fragment_docker(workspace, spec.board, "/workspace", [], timeout)
        )
        mcuboot_diag: KconfigDiagnostics | None = None
        if spec.mcuboot:
            mcuboot_diag = parse_diagnostics(
                _configure_fragment_docker(
                    workspace,
                    spec.board,
                    MCUBOOT_APP_DIR,
                    ["-DEXTRA_CONF_FILE=/workspace/frag.conf"],
                    timeout,
                )
            )
    except subprocess.TimeoutExpired:
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=False,
            details=[],
            error=f"Kconfig configure timed out after {timeout}s",
            duration_seconds=timeout,
        )
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    if not app_diag.ran or (mcuboot_diag is not None and not mcuboot_diag.ran):
        problems = ["Kconfig never ran (configure failed before parsing Kconfig)"]
    else:
        problems = judge(generated_code, app_diag, mcuboot_diag)
    passed = not problems
    return LayerResult(
        layer=1,
        name="compile_gate",
        passed=passed,
        details=[
            CheckDetail(
                check_name="kconfig_fragment_valid",
                passed=passed,
                expected="each assigned symbol exists, is settable, takes its value",
                actual="valid" if passed else "; ".join(problems)[:500],
                check_type="compile",
            )
        ],
        error="\n".join(problems)[:4000] if problems else None,
        duration_seconds=time.monotonic() - start,
    )


def _run_devicetree_gate(
    generated_code: str,
    spec: DevicetreeCheckSpec,
    timeout: float,
    build_mode: str,
) -> LayerResult:
    """Layer 1 for devicetree-overlay cases: let Zephyr's devicetree judge it.

    Configures a stub application with the output as ``app.overlay`` on the
    case's board. The overlay is merged into the board devicetree and checked
    against the bindings; see :mod:`embedeval.devicetree_check`.
    """
    if build_mode != "docker":
        return _fragment_env_skipped("Devicetree", build_mode)

    start = time.monotonic()
    workspace = _make_stub_workspace("embedeval_dt_")
    try:
        (workspace / "prj.conf").write_text("")
        (workspace / "app.overlay").write_text(generated_code)
        log = _configure_fragment_docker(
            workspace, spec.board, "/workspace", [], timeout
        )
    except subprocess.TimeoutExpired:
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=False,
            details=[],
            error=f"Devicetree configure timed out after {timeout}s",
            duration_seconds=timeout,
        )
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    problems = judge_devicetree(parse_devicetree_log(log))
    passed = not problems
    return LayerResult(
        layer=1,
        name="compile_gate",
        passed=passed,
        details=[
            CheckDetail(
                check_name="devicetree_overlay_valid",
                passed=passed,
                expected=f"overlay merges into {spec.board} and satisfies its bindings",
                actual="valid" if passed else "; ".join(problems)[:500],
                check_type="compile",
            )
        ],
        error="\n".join(problems)[:4000] if problems else None,
        duration_seconds=time.monotonic() - start,
    )


def missing_images(case_dirs: Iterable[Path]) -> list[str]:
    """Docker images these cases build in that are not on this host.

    Empty unless builds run in Docker. Without its image every case of an SDK
    fails L1 the way a compile error does (2026-07: 75 such failures in one
    published-looking run).
    """
    if _get_build_mode() != "docker":
        return []
    needed: set[str] = set()
    for case_dir in case_dirs:
        if _is_esp_idf_case(case_dir):
            needed.add(esp_idf.image())
        elif _is_stm32_case(case_dir):
            needed.add(stm32.image())
        elif _is_l1_skipped(case_dir):
            continue
        elif _linux_spec(case_dir) is not None:
            needed.add(linux_build.image())
        elif _is_fragment_case(case_dir) or (case_dir / "CMakeLists.txt").is_file():
            needed.add(_get_docker_image())
    return [
        name
        for name in sorted(needed)
        if subprocess.run(
            ["docker", "image", "inspect", name], capture_output=True, check=False
        ).returncode
        != 0
    ]


def _run_linux_gate(
    generated_code: str,
    spec: LinuxCheckSpec,
    timeout: float,
    build_mode: str,
) -> LayerResult:
    """Layer 1 for embedded-linux cases; see :mod:`embedeval.linux_build`."""
    if build_mode != "docker":
        return _fragment_env_skipped("Linux", build_mode)

    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="embedeval_linux_") as tmpdir:
        # The container may map to another user; the default 0700 would hide
        # the answer from it.
        os.chmod(tmpdir, 0o755)
        Path(tmpdir, "main.c").write_text(generated_code, encoding="utf-8")
        cmd = linux_build.build_command(Path(tmpdir), spec.kind, spec.kernel, timeout)
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout + 30,
            )
        except subprocess.TimeoutExpired:
            return LayerResult(
                layer=1,
                name="compile_gate",
                passed=False,
                details=[],
                error=f"Linux build timed out after {timeout}s",
                duration_seconds=timeout,
            )
    if result.returncode in _DOCKER_FAILED:
        # Missing image or dead daemon: says nothing about the answer.
        raise RuntimeError(
            f"{linux_build.image()} could not run (exit {result.returncode}): "
            f"{(result.stderr or '').strip()[-400:]}"
        )
    passed = result.returncode == 0
    target = f"{spec.kind} {spec.kernel}" if spec.kernel else spec.kind
    return LayerResult(
        layer=1,
        name="compile_gate",
        passed=passed,
        details=[
            CheckDetail(
                check_name="linux_build",
                passed=passed,
                expected=f"linux-build {target} succeeds",
                actual=f"exit code {result.returncode}",
                check_type="compile",
            )
        ],
        error=None
        if passed
        else _extract_build_errors(result.stdout or "", result.stderr or ""),
        duration_seconds=time.monotonic() - start,
    )


def _run_compile_docker(
    case_dir: Path,
    generated_code: str,
    timeout: float,
    build_dir: Path | None = None,
) -> LayerResult:
    """Run west build inside Docker container.

    Uses shared build_dir from evaluate() if provided, otherwise creates
    a temporary one (legacy path for direct calls).
    """
    board = _get_build_board(case_dir)
    own_build_dir = build_dir is None
    if own_build_dir:
        build_dir = _prepare_build_dir(case_dir, generated_code)

    try:
        start = time.monotonic()
        cmd = [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "",
            "-v",
            f"{build_dir}:/workspace",
            "-w",
            "/workspace",
            _get_docker_image(),
            "west",
            "build",
            "-b",
            board,
            "/workspace",
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
        elapsed = time.monotonic() - start
        passed = result.returncode == 0

        error_output = ""
        if not passed:
            error_output = _extract_build_errors(
                result.stdout or "", result.stderr or ""
            )

        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=passed,
            details=[
                CheckDetail(
                    check_name="west_build_docker",
                    passed=passed,
                    expected="exit code 0",
                    actual=f"exit code {result.returncode}",
                    check_type="compile",
                )
            ],
            error=error_output[:4000] if not passed else None,
            duration_seconds=elapsed,
        )
    except subprocess.TimeoutExpired:
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=False,
            details=[],
            error=f"Docker build timed out after {timeout}s",
            duration_seconds=timeout,
        )
    finally:
        if own_build_dir:
            assert build_dir is not None
            _remove_build_dir(build_dir)


def _run_compile_local(
    case_dir: Path,
    generated_code: str,
    timeout: float,
    build_dir: Path | None = None,
) -> LayerResult:
    """Run west build locally (requires ZEPHYR_BASE)."""
    board = _get_build_board(case_dir)
    own_build_dir = build_dir is None
    if own_build_dir:
        build_dir = _prepare_build_dir(case_dir, generated_code)

    try:
        start = time.monotonic()
        result = subprocess.run(
            ["west", "build", "-b", board, str(build_dir)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            cwd=str(build_dir),
        )
        elapsed = time.monotonic() - start
        passed = result.returncode == 0
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=passed,
            details=[
                CheckDetail(
                    check_name="west_build",
                    passed=passed,
                    expected="exit code 0",
                    actual=f"exit code {result.returncode}",
                    check_type="compile",
                )
            ],
            error=(
                _extract_build_errors(result.stdout or "", result.stderr or "")[:4000]
                if not passed
                else None
            ),
            duration_seconds=elapsed,
        )
    except subprocess.TimeoutExpired:
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=False,
            details=[],
            error=f"Build timed out after {timeout}s",
            duration_seconds=timeout,
        )
    finally:
        if own_build_dir:
            assert build_dir is not None
            _remove_build_dir(build_dir)


def _run_runtime(
    case_dir: Path,
    generated_code: str,
    timeout: float,
    build_dir: Path | None = None,
) -> LayerResult:
    """Layer 2: Runtime execution.

    For Docker mode: runs `west build -t run` inside Docker using the shared
    build_dir (which already has L1 build artifacts).
    For local mode: runs `west build -t run` on the host.

    native_sim and QEMU (`qemu_*`) boards execute; hardware targets
    (nrf52840dk, etc.) are skipped since they need physical hardware.
    """
    if _is_fragment_case(case_dir):
        return LayerResult(
            layer=2,
            name="runtime_execution",
            passed=True,
            details=[
                CheckDetail(
                    check_name="build_env",
                    passed=True,
                    expected="an executable build",
                    actual="skipped (configuration fragment: nothing to run)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    if not (case_dir / "CMakeLists.txt").is_file():
        logger.info("No CMakeLists.txt, skipping runtime execution (pass)")
        return LayerResult(
            layer=2,
            name="runtime_execution",
            passed=True,
            details=[
                CheckDetail(
                    check_name="build_env",
                    passed=True,
                    expected="CMakeLists.txt present",
                    actual="skipped (not a compilable case)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    if _is_l1_skipped(case_dir):
        logger.info("l1_skip set, skipping runtime execution (pass)")
        return LayerResult(
            layer=2,
            name="runtime_execution",
            passed=True,
            details=[
                CheckDetail(
                    check_name="build_env",
                    passed=True,
                    expected="l1_skip not set",
                    actual="skipped (l1_skip: reference does not compile)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    if _is_l2_skipped(case_dir):
        logger.info("l2_skip set, skipping runtime execution (pass)")
        return LayerResult(
            layer=2,
            name="runtime_execution",
            passed=True,
            details=[
                CheckDetail(
                    check_name="runtime_skip",
                    passed=True,
                    expected="l2_skip not set",
                    actual="skipped (l2_skip: peripheral unavailable on native_sim)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    if not _build_env_available():
        logger.info("Build not available, skipping runtime execution (pass)")
        return LayerResult(
            layer=2,
            name="runtime_execution",
            passed=True,
            details=[
                CheckDetail(
                    check_name="build_env",
                    passed=True,
                    expected="build environment available",
                    actual="skipped (build not enabled)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    # native_sim (including qualified variants) and QEMU boards execute
    # without hardware
    board = _get_build_board(case_dir)
    if not _is_runnable_board(board):
        logger.info("Board %s requires hardware, skipping runtime (pass)", board)
        return LayerResult(
            layer=2,
            name="runtime_execution",
            passed=True,
            details=[
                CheckDetail(
                    check_name="runtime_skip",
                    passed=True,
                    expected="runtime execution",
                    actual=f"skipped (board {board} requires hardware)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    build_mode = _get_build_mode()

    if build_dir is None:
        return LayerResult(
            layer=2,
            name="runtime_execution",
            passed=True,
            details=[
                CheckDetail(
                    check_name="runtime_skip",
                    passed=True,
                    expected="runtime execution",
                    actual="skipped (no build artifacts from L1)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    if build_mode == "docker":
        # `timeout` inside the container is what actually stops the firmware.
        # subprocess's own timeout only kills the local `docker run` client —
        # the container keeps executing the while(1) loop forever, and with one
        # leaked container per runtime case a full benchmark accumulated 100+
        # of them until the host ran out of memory and killed the run
        # (2026-09-09). `--rm` then reaps the container on its own exit.
        cmd = [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "",
            "-v",
            f"{build_dir}:/workspace",
            "-w",
            "/workspace",
            _get_docker_image(),
            "timeout",
            "--signal=KILL",
            str(int(RUNTIME_TIMEOUT)),
            "west",
            "build",
            "-t",
            "run",
        ]
        cwd = None
    else:
        cmd = ["west", "build", "-t", "run"]
        cwd = str(build_dir)

    # Embedded firmware runs forever (while(1) loops). We run for a short
    # window, capture whatever output appears, then kill the process.
    # Success = process started + expected output keywords found.
    # In docker mode the in-container `timeout` is the primary stop; give the
    # local client a slightly longer leash so that one fires first and the
    # container exits (and is reaped) instead of being orphaned.
    rt_timeout = RUNTIME_TIMEOUT + 5 if build_mode == "docker" else RUNTIME_TIMEOUT
    hidden_tests = has_hidden_tests(case_dir)
    # A failing Ztest suite exits 1 (through `west build -t run`); that is a
    # graded failure reported below, not a failure to start.
    ok_codes = (0, 1, 124, 137) if hidden_tests else (0, 124, 137)
    start = time.monotonic()
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=rt_timeout,
            cwd=cwd,
        )
        # Process exited on its own — check exit code
        elapsed = time.monotonic() - start
        stdout = result.stdout + result.stderr
        # 124/137 = `timeout` stopped the firmware (TERM / KILL). For a while(1)
        # program that is the expected outcome, not a failure to start.
        exited_ok = result.returncode in ok_codes
    except subprocess.TimeoutExpired as exc:
        # Expected: firmware runs forever, we killed it after rt_timeout
        elapsed = time.monotonic() - start
        stdout = (exc.stdout or b"").decode(errors="replace") + (
            exc.stderr or b""
        ).decode(errors="replace")
        exited_ok = True  # timeout is normal for embedded firmware

    details: list[CheckDetail] = [
        CheckDetail(
            check_name="runtime_started",
            passed=exited_ok,
            expected="process started successfully",
            actual=f"ran for {elapsed:.1f}s",
            check_type="runtime",
        )
    ]

    # A Zephyr fatal error does not always end the process. Under QEMU the
    # CPU halts and the emulator idles until the timeout kills it (exit 137,
    # read above as a normal stop); on any board a fault in a non-essential
    # thread aborts that thread and the rest of the firmware keeps running.
    # The exit code alone would call both a clean run.
    fatal = FATAL_ERROR_MARKER in stdout
    details.append(
        CheckDetail(
            check_name="no_fatal_error",
            passed=not fatal,
            expected="no Zephyr fatal error during the run",
            actual="fatal error reported" if fatal else "none",
            check_type="runtime",
        )
    )
    exited_ok = exited_ok and not fatal

    if _memory_checked(case_dir):
        reports = _ASAN_SUMMARY_RE.findall(stdout)
        details.append(
            CheckDetail(
                check_name="no_memory_error",
                passed=not reports,
                expected="no AddressSanitizer report during the run",
                actual=reports[0][:300] if reports else "none",
                check_type="runtime",
            )
        )
        exited_ok = exited_ok and not reports

    if hidden_tests:
        problems = judge_ztest(parse_ztest_log(stdout)) if exited_ok else []
        tests_passed = exited_ok and not problems
        details.append(
            CheckDetail(
                check_name="hidden_tests",
                passed=tests_passed,
                expected="every hidden Ztest suite passes",
                actual="all passed"
                if tests_passed
                else "; ".join(problems)[:1000] or "run failed before the tests",
                check_type="runtime",
            )
        )
        exited_ok = tests_passed

    # Validate output against expected_output.txt
    expected_file = case_dir / "checks" / "expected_output.txt"
    if expected_file.exists() and exited_ok:
        expected_keywords = [
            kw.strip()
            for kw in expected_file.read_text(encoding="utf-8").strip().splitlines()
            if kw.strip()
        ]
        missing = [kw for kw in expected_keywords if kw not in stdout]
        output_passed = len(missing) == 0
        details.append(
            CheckDetail(
                check_name="output_validation",
                passed=output_passed,
                expected=f"Keywords: {expected_keywords}",
                actual="all found" if output_passed else f"Missing: {missing}",
                check_type="runtime",
            )
        )
        passed = exited_ok and output_passed
    else:
        # No expected_output.txt — pass if process started OK
        passed = exited_ok

    return LayerResult(
        layer=2,
        name="runtime_execution",
        passed=passed,
        details=details,
        error=stdout[-4000:] if not passed else None,
        duration_seconds=elapsed,
    )


def _run_behavioral(case_dir: Path, generated_code: str) -> LayerResult:
    """Layer 3: Behavioral assertion checks from case checks/behavior.py."""
    checks_module = _load_check_module(case_dir, "behavior")
    if checks_module is None:
        return LayerResult(
            layer=3,
            name="static_heuristic",
            passed=True,
            details=[],
            error=None,
            duration_seconds=0.0,
        )

    return _execute_check_module(
        checks_module, generated_code, layer=3, name="static_heuristic"
    )


def _run_mutant_checks(case_dir: Path, generated_code: str) -> LayerResult:
    """Layer 4: Mutation meta-verification.

    Loads negatives.py NEGATIVES data, applies each must_fail mutation to
    the generated code, and verifies that L0/L3 checks detect the seeded bug.
    This tests benchmark check quality, not LLM quality — L4 failures do not
    affect the overall case pass/fail determination.
    """
    start = time.monotonic()
    negatives = _load_negatives(case_dir)
    if negatives is None:
        return LayerResult(
            layer=4,
            name="test_quality_proof",
            passed=True,
            details=[],
            error=None,
            duration_seconds=0.0,
        )

    details: list[CheckDetail] = []
    for neg in negatives:
        if "must_fail" not in neg:
            continue

        name = neg.get("name", "unknown")
        try:
            mutated_code = neg["mutation"](generated_code)
        except Exception as exc:
            logger.debug("Mutation '%s' raised: %s", name, exc)
            details.append(
                CheckDetail(
                    check_name=f"mutation_{name}",
                    passed=True,
                    expected="mutation applied",
                    actual=f"skipped (mutation error: {exc})",
                    check_type="mutation",
                )
            )
            continue

        if mutated_code == generated_code:
            details.append(
                CheckDetail(
                    check_name=f"mutation_{name}",
                    passed=True,
                    expected="mutation applied",
                    actual="skipped (code unchanged by mutation)",
                    check_type="mutation",
                )
            )
            continue

        # Run L0 + L3 checks on the mutated code
        all_check_details: list[CheckDetail] = []
        static_result = _run_static_checks(case_dir, mutated_code)
        all_check_details.extend(static_result.details)
        behavior_result = _run_behavioral(case_dir, mutated_code)
        all_check_details.extend(behavior_result.details)

        # Verify that must_fail checks actually fail on mutated code
        all_caught = True
        missed: list[str] = []
        for check_name in neg["must_fail"]:
            matching = [d for d in all_check_details if d.check_name == check_name]
            if not matching or any(d.passed for d in matching):
                all_caught = False
                missed.append(check_name)

        details.append(
            CheckDetail(
                check_name=f"mutation_{name}",
                passed=all_caught,
                expected=f"checks {neg['must_fail']} detect mutation",
                actual="caught" if all_caught else f"missed: {missed}",
                check_type="mutation",
            )
        )

    elapsed = time.monotonic() - start
    all_passed = all(d.passed for d in details) if details else True
    return LayerResult(
        layer=4,
        name="test_quality_proof",
        passed=all_passed,
        details=details,
        error=None,
        duration_seconds=elapsed,
    )


def _load_negatives(case_dir: Path) -> list[dict[str, Any]] | None:
    """Load NEGATIVES mutation data from checks/negatives.py."""
    module = _load_check_module(case_dir, "negatives")
    if module is None:
        return None
    negatives: list[dict[str, Any]] | None = getattr(module, "NEGATIVES", None)
    if not negatives:
        return None
    return negatives


def _load_check_module(case_dir: Path, module_name: str) -> ModuleType | None:
    """Load a check module from the case's checks/ directory."""
    module_path = case_dir / "checks" / f"{module_name}.py"
    if not module_path.is_file():
        logger.debug("Check module not found: %s", module_path)
        return None

    spec = importlib.util.spec_from_file_location(
        f"case_checks.{module_name}", module_path
    )
    if spec is None or spec.loader is None:
        logger.warning("Could not load module spec: %s", module_path)
        return None

    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        logger.warning("Failed to execute check module %s: %s", module_path, exc)
        return None
    return module


def _execute_check_module(
    module: ModuleType,
    generated_code: str,
    layer: int,
    name: str,
) -> LayerResult:
    """Execute a check module's run_checks function."""
    run_checks = getattr(module, "run_checks", None)
    if run_checks is None:
        return LayerResult(
            layer=layer,
            name=name,
            passed=False,
            details=[],
            error="Check module missing run_checks() function",
            duration_seconds=0.0,
        )

    try:
        details: list[CheckDetail] = run_checks(generated_code)
        all_passed = all(d.passed for d in details)
        return LayerResult(
            layer=layer,
            name=name,
            passed=all_passed,
            details=details,
            error=None,
            duration_seconds=0.0,
        )
    except Exception as exc:
        logger.error("Check module raised exception: %s", exc)
        return LayerResult(
            layer=layer,
            name=name,
            passed=False,
            details=[],
            error=str(exc),
            duration_seconds=0.0,
        )


def _load_case_meta(case_dir: Path) -> CaseMetadata | None:
    """Load and cache CaseMetadata for a case directory.

    Uses the canonical Pydantic model from runner.load_case_metadata()
    so metadata parsing is consistent across all components.
    """
    from embedeval.runner import load_case_metadata

    return load_case_metadata(case_dir)


def _is_l1_skipped(case_dir: Path) -> bool:
    """Check if case has l1_skip flag (reference doesn't compile for target board).

    Cases marked l1_skip: true in metadata.yaml have reference solutions that
    cannot compile for their declared build_board. L1/L2 are skipped (auto-pass)
    so only L0 and L3 checks are evaluated.
    """
    meta = _load_case_meta(case_dir)
    return meta.l1_skip if meta is not None else False


def _is_l2_skipped(case_dir: Path) -> bool:
    """Check if case has l2_skip flag (peripheral unavailable on native_sim).

    Cases marked l2_skip: true in metadata.yaml target peripherals that
    cannot function on native_sim at runtime (e.g., BLE controller, network
    sockets). L2 is skipped (auto-pass) so only L0, L1, and L3 are evaluated.
    """
    meta = _load_case_meta(case_dir)
    return meta.l2_skip if meta is not None else False


def _get_build_mode() -> str:
    """Return the build mode: 'docker', 'local', or 'skip'.

    EMBEDEVAL_ENABLE_BUILD values:
    - 'docker': Run west build inside Docker container (embedeval-zephyr image)
    - '1' or 'local': Run west build locally (requires ZEPHYR_BASE)
    - unset or other: Skip compilation (auto-pass)
    """
    val = os.environ.get("EMBEDEVAL_ENABLE_BUILD", "").lower()
    if val == "docker":
        return "docker"
    if val in ("1", "local"):
        return "local"
    return "skip"


def _build_env_available() -> bool:
    """Check if Zephyr build environment is ready for compilation."""
    return _get_build_mode() != "skip"


def _get_docker_image() -> str:
    """Return Docker image name for Zephyr compilation."""
    return os.environ.get("EMBEDEVAL_DOCKER_IMAGE", "embedeval-zephyr:latest")


def _get_build_board(case_dir: Path) -> str:
    """Read build_board from metadata.yaml, default to native_sim."""
    meta = _load_case_meta(case_dir)
    if meta is not None and meta.build_board:
        return _resolve_native_sim_board(meta.build_board)
    return _resolve_native_sim_board("native_sim")


def _is_native_sim_board(board: str) -> bool:
    """True for native_sim and its qualified variants (native_sim/native/64).

    Only these execute on the host, so L2 runs for them and auto-passes for
    hardware targets. The qualified form has to count: once
    EMBEDEVAL_NATIVE_SIM_BOARD remaps the plain name, a bare `!=
    "native_sim"` test classifies every remapped case as hardware and
    auto-passes L2 — the 2026-09-08 opus5 run recorded 0 runtime failures
    where claude-sonnet-5 had 18.
    """
    return board == "native_sim" or board.startswith("native_sim/")


def _is_runnable_board(board: str) -> bool:
    """True for boards L2 can execute without hardware: native_sim or QEMU.

    The Zephyr SDK in the benchmark image ships qemu-system-{arm,x86_64,
    riscv64,...}, and `west build -t run` boots a `qemu_*` board the same way
    it starts native_sim. QEMU covers what native_sim cannot: features that
    depend on a real architecture (the thread analyzer is `!ARCH_POSIX`,
    userspace memory domains need an MPU/MMU).
    """
    return _is_native_sim_board(board) or board.startswith("qemu_")


def _resolve_native_sim_board(board: str) -> str:
    """Map plain `native_sim` to the host-appropriate variant.

    `native_sim` is Zephyr's 32-bit POSIX target and cannot be configured on a
    host without a 32-bit toolchain — aarch64 Zephyr CI images ship none, so
    CMake aborts with "target native_sim/native/64 instead" before a single
    line of the generated code is compiled. Every native_sim case then fails
    L1 for reasons that have nothing to do with the model (2026-09-08 opus5
    run: 53 such failures). Set
    EMBEDEVAL_NATIVE_SIM_BOARD=native_sim/native/64 on such hosts.

    Only the bare `native_sim` default is remapped; cases pinning a specific
    board (nrf52840dk/nrf52840, esp32, ...) are left untouched.
    """
    if board != "native_sim":
        return board
    return os.environ.get("EMBEDEVAL_NATIVE_SIM_BOARD") or "native_sim"


def _esp_idf_env_available() -> bool:
    """Check if ESP-IDF builds can run.

    Docker mode builds in Espressif's image (``esp_idf.image()``); local
    mode needs an ESP-IDF checkout on the host (``IDF_PATH``).
    """
    mode = _get_build_mode()
    if mode == "docker":
        return True
    return mode == "local" and os.environ.get("IDF_PATH") is not None


def _is_esp_idf_case(case_dir: Path) -> bool:
    """Return True if this case targets ESP-IDF rather than Zephyr.

    Detection strategy (first match wins):
    1. metadata.yaml ``platform: esp_idf``
    2. case directory contains an ``sdkconfig.defaults`` file
    """
    from embedeval.models import EvalPlatform

    meta = _load_case_meta(case_dir)
    if meta is not None and meta.platform == EvalPlatform.ESP_IDF:
        return True
    # Fall back to presence of sdkconfig.defaults (ESP-IDF project marker)
    return (case_dir / "sdkconfig.defaults").is_file()


def _run_compile_esp_idf(
    case_dir: Path,
    generated_code: str,
    timeout: float,
    build_dir: Path | None = None,
) -> LayerResult:
    """Layer 1: ESP-IDF compilation via ``idf.py build``.

    Docker mode builds in Espressif's image; local mode runs the host's
    ``idf.py``. Either way the answer is built in a throwaway project
    (``build_dir`` from :func:`esp_idf.prepare_project`), never in the case
    directory — the previous version wrote ``main/main.c`` into the case.
    """
    if not _esp_idf_env_available():
        logger.info("ESP-IDF not available, skipping compile gate (pass)")
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=True,
            details=[
                CheckDetail(
                    check_name="esp_idf_available",
                    passed=True,
                    expected="ESP-IDF build environment",
                    actual="skipped (ESP-IDF not available)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    owns_project = build_dir is None
    project = build_dir or esp_idf.prepare_project(case_dir, generated_code)
    meta = _load_case_meta(case_dir)
    target = esp_idf.target_for(meta.build_board if meta is not None else None)
    if _get_build_mode() == "docker":
        cmd = esp_idf.build_command(project, target, timeout)
    else:
        cmd = ["idf.py", f"-DIDF_TARGET={target}", "build"]

    start = time.monotonic()
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout + 30,
            cwd=str(project),
        )
        passed = result.returncode == 0
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=passed,
            details=[
                CheckDetail(
                    check_name="idf_build",
                    passed=passed,
                    expected="exit code 0",
                    actual=f"exit code {result.returncode}",
                    check_type="compile",
                )
            ],
            error=None
            if passed
            else _extract_build_errors(result.stdout or "", result.stderr or ""),
            duration_seconds=time.monotonic() - start,
        )
    except subprocess.TimeoutExpired:
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=False,
            details=[],
            error=f"ESP-IDF build timed out after {timeout}s",
            duration_seconds=timeout,
        )
    finally:
        if owns_project:
            _remove_build_dir(project, image=esp_idf.image())


def _runtime_skipped(reason: str) -> LayerResult:
    """An L2 result for a case whose firmware is not run."""
    return LayerResult(
        layer=2,
        name="runtime_execution",
        passed=True,
        details=[
            CheckDetail(
                check_name="runtime_skip",
                passed=True,
                expected="runtime execution",
                actual=reason,
                check_type="environment",
            )
        ],
        error=None,
        duration_seconds=0.0,
    )


def _run_runtime_esp_idf(case_dir: Path, build_dir: Path | None) -> LayerResult:
    """Layer 2: run an ESP-IDF build under Espressif QEMU.

    Runs only in Docker mode, after a successful L1 (``build_dir`` holds the
    build), for cases without ``l2_skip``. Cases whose reference cannot run
    its main path in the emulator (no Wi-Fi AP, no BT controller, no I2C/SPI
    device, no ADC, deep sleep) carry ``l2_skip`` and are graded at compile
    level. A panic fails the run; ``checks/expected_output.txt`` keywords
    are matched against what the app printed after ``app_main()`` started.
    """
    if _is_l2_skipped(case_dir):
        return _runtime_skipped("skipped (l2_skip: not runnable under QEMU)")
    if (
        _get_build_mode() != "docker"
        or build_dir is None
        or not (build_dir / "build").is_dir()
    ):
        return _runtime_skipped("skipped (no ESP-IDF build to run)")

    cmd = esp_idf.qemu_command(build_dir)
    start = time.monotonic()
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=esp_idf.QEMU_SECONDS + 60,
        )
        log = (result.stdout or "") + (result.stderr or "")
        # 137: the in-container timeout stopped QEMU (normal end of the run).
        started = result.returncode in (0, 124, 137) and "Calling app_main()" in log
    except subprocess.TimeoutExpired as exc:
        log = (
            (exc.stdout or b"").decode(errors="replace")
            if isinstance(exc.stdout, bytes)
            else (exc.stdout or "")
        )
        started = "Calling app_main()" in log
    elapsed = time.monotonic() - start

    details = [
        CheckDetail(
            check_name="runtime_started",
            passed=started,
            expected="firmware boots and app_main() runs under QEMU",
            actual=f"ran for {elapsed:.1f}s" if started else "app_main() never ran",
            check_type="runtime",
        )
    ]
    panic = esp_idf.find_panic(log)
    details.append(
        CheckDetail(
            check_name="no_fatal_error",
            passed=panic is None,
            expected="no panic, abort or failed assert",
            actual=panic or "none",
            check_type="runtime",
        )
    )
    passed = started and panic is None
    expected_file = case_dir / "checks" / "expected_output.txt"
    if expected_file.exists() and passed:
        out = esp_idf.app_output(log)
        keywords = [
            kw.strip()
            for kw in expected_file.read_text(encoding="utf-8").splitlines()
            if kw.strip()
        ]
        missing = [kw for kw in keywords if kw not in out]
        details.append(
            CheckDetail(
                check_name="output_validation",
                passed=not missing,
                expected=f"Keywords: {keywords}",
                actual="all found" if not missing else f"Missing: {missing}",
                check_type="runtime",
            )
        )
        passed = not missing
    return LayerResult(
        layer=2,
        name="runtime_execution",
        passed=passed,
        details=details,
        error=None if passed else _esp_failure_excerpt(log, panic),
        duration_seconds=elapsed,
    )


def _esp_failure_excerpt(log: str, panic: str | None) -> str:
    """The part of a failed QEMU log worth reading.

    After a panic the chip reboots and the bootloader output fills the tail,
    so the excerpt starts just before the first panic line.
    """
    if panic is not None:
        idx = log.find(panic)
        return log[max(0, idx - 800) : idx + 2400]
    return log[-4000:]


def _is_stm32_case(case_dir: Path) -> bool:
    """Return True if this case targets STM32 HAL."""
    from embedeval.models import EvalPlatform

    meta = _load_case_meta(case_dir)
    return meta is not None and meta.platform == EvalPlatform.STM32_HAL


def _stm32_env_available() -> bool:
    """Check if STM32 builds can run.

    Docker mode builds in ``embedeval-stm32`` (``docker/stm32``); local mode
    needs the HAL on the host (``STM32_HAL_PATH``) and only compiles.
    """
    mode = _get_build_mode()
    if mode == "docker":
        return True
    return mode == "local" and os.environ.get("STM32_HAL_PATH") is not None


def _run_compile_stm32_docker(generated_code: str, timeout: float) -> LayerResult:
    """Compile and link an STM32F407 answer in ``embedeval-stm32``.

    ``stm32-build`` links against the HAL/LL drivers, the CMSIS startup code
    and, when the answer includes a FreeRTOS header, the FreeRTOS kernel, so
    a call to a HAL function that does not exist fails here. Until 2026-12
    STM32 cases never compiled in a benchmark run (``STM32_HAL_PATH`` was
    never set) and L1 auto-passed. The container runs as the host user, so
    the build tree is removable without Docker.
    """
    with tempfile.TemporaryDirectory(prefix="embedeval_stm32_") as tmpdir:
        Path(tmpdir, "main.c").write_text(generated_code, encoding="utf-8")
        cmd = stm32.build_command(Path(tmpdir), timeout)
        start = time.monotonic()
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout + 30,
            )
        except subprocess.TimeoutExpired:
            return LayerResult(
                layer=1,
                name="compile_gate",
                passed=False,
                details=[],
                error=f"STM32 build timed out after {timeout}s",
                duration_seconds=timeout,
            )
        passed = result.returncode == 0
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=passed,
            details=[
                CheckDetail(
                    check_name="stm32_build",
                    passed=passed,
                    expected="compiles and links (exit code 0)",
                    actual=f"exit code {result.returncode}",
                    check_type="compile",
                )
            ],
            error=None
            if passed
            else _extract_build_errors(result.stdout or "", result.stderr or ""),
            duration_seconds=time.monotonic() - start,
        )


def _run_compile_stm32(
    case_dir: Path, generated_code: str, timeout: float
) -> LayerResult:
    """Layer 1: STM32 HAL compilation via arm-none-eabi-gcc."""
    if not _stm32_env_available():
        logger.info("STM32 toolchain not available, skipping compile gate (pass)")
        return LayerResult(
            layer=1,
            name="compile_gate",
            passed=True,
            details=[
                CheckDetail(
                    check_name="stm32_available",
                    passed=True,
                    expected="STM32 build environment",
                    actual="skipped (STM32 toolchain not available)",
                    check_type="environment",
                )
            ],
            error=None,
            duration_seconds=0.0,
        )

    if _get_build_mode() == "docker":
        return _run_compile_stm32_docker(generated_code, timeout)

    hal_path = os.environ["STM32_HAL_PATH"]

    with tempfile.TemporaryDirectory() as tmpdir:
        src_file = Path(tmpdir) / "main.c"
        src_file.write_text(generated_code, encoding="utf-8")

        cmd = [
            "arm-none-eabi-gcc",
            "-c",
            "-mcpu=cortex-m4",
            "-mthumb",
            "-DSTM32F407xx",
            "-DUSE_HAL_DRIVER",
            f"-I{hal_path}/CMSIS/Include",
            f"-I{hal_path}/CMSIS/Device/ST/STM32F4xx/Include",
            f"-I{hal_path}/HAL_Driver/Inc",
            "-Wall",
            "-o",
            "/dev/null",
            str(src_file),
        ]

        try:
            start = time.monotonic()
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout,
                cwd=tmpdir,
            )
            elapsed = time.monotonic() - start
            passed = result.returncode == 0
            return LayerResult(
                layer=1,
                name="compile_gate",
                passed=passed,
                details=[
                    CheckDetail(
                        check_name="stm32_gcc",
                        passed=passed,
                        expected="exit code 0",
                        actual=f"exit code {result.returncode}",
                        check_type="compile",
                    )
                ],
                error=result.stderr if not passed else None,
                duration_seconds=elapsed,
            )
        except subprocess.TimeoutExpired:
            return LayerResult(
                layer=1,
                name="compile_gate",
                passed=False,
                details=[],
                error=f"STM32 build timed out after {timeout}s",
                duration_seconds=timeout,
            )
