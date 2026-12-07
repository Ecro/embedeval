"""Behavioral checks for DMA channel priority configuration."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import resolve_define
from embedeval.check_utils import strip_comments
from embedeval.check_utils import strip_string_literals

_SIGNATURE = re.compile(
    r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\(([^;{]*?)\)\s*\{", re.MULTILINE | re.DOTALL
)


def _split_args(text: str) -> list[str]:
    """Split an argument list on commas outside nested brackets."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [p.strip() for p in parts]


def _const_value(code: str, expr: str) -> int | None:
    """Integer value of a literal or a #define name (parentheses stripped)."""
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", expr):
        return int(expr, 16)
    if expr.isdigit():
        return int(expr)
    if re.fullmatch(r"\w+", expr):
        return resolve_define(code, expr)
    return None


def _priority_values(code: str) -> list[int]:
    """Every value ``channel_priority`` can be assigned.

    Literals and #define names resolve directly. When the right-hand side is a
    parameter of a per-channel setup helper (``cfg->channel_priority =
    priority``), the argument passed at each call site of that helper is used.
    """
    text = strip_string_literals(strip_comments(code))
    values: list[int] = []
    for match in re.finditer(r"channel_priority\s*=\s*([^;,}\n]+)", text):
        expr = match.group(1).strip()
        value = _const_value(code, expr)
        if value is not None:
            values.append(value)
            continue
        if not re.fullmatch(r"\w+", expr):
            continue
        for sig in _SIGNATURE.finditer(text):
            open_brace = sig.end() - 1
            depth, end = 0, open_brace
            for end in range(open_brace, len(text)):
                depth += {"{": 1, "}": -1}.get(text[end], 0)
                if depth == 0:
                    break
            if not open_brace < match.start() < end:
                continue
            params = [re.findall(r"\w+", p)[-1:] for p in _split_args(sig.group(2))]
            if [expr] not in params:
                break
            index = params.index([expr])
            for call in re.finditer(rf"\b{re.escape(sig.group(1))}\s*\(", text):
                if call.start() == sig.start(1):
                    continue
                depth, pos = 1, call.end()
                while pos < len(text) and depth:
                    depth += {"(": 1, ")": -1}.get(text[pos], 0)
                    pos += 1
                args = _split_args(text[call.end() : pos - 1])
                if index < len(args):
                    arg_value = _const_value(code, args[index])
                    if arg_value is not None:
                        values.append(arg_value)
            break
    return values


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA channel priority behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Different priority values used (not same for both channels)
    priority_matches = _priority_values(generated_code)
    different_priorities = len(set(priority_matches)) >= 2
    details.append(
        CheckDetail(
            check_name="different_priority_values",
            passed=different_priorities,
            expected="Two channels configured with different priority values",
            actual=f"priorities found: {priority_matches}" if priority_matches else "priority values not found",
            check_type="constraint",
        )
    )

    # Check 2: Both channels configured before either is started
    # All dma_config calls should appear before dma_start calls
    last_config_pos = generated_code.rfind("dma_config(")
    first_start_pos = find_in_code(generated_code, "dma_start(")
    configs_before_starts = (
        last_config_pos != -1
        and first_start_pos != -1
        and last_config_pos < first_start_pos
    )
    details.append(
        CheckDetail(
            check_name="both_channels_configured_before_start",
            passed=configs_before_starts,
            expected="All dma_config() calls before any dma_start() call",
            actual="correct order" if configs_before_starts else "wrong order — configure both before starting",
            check_type="constraint",
        )
    )

    # Check 3: Completion synchronization for both channels
    sem_count = generated_code.count("k_sem_take") + generated_code.count("K_SEM_DEFINE")
    has_dual_sync = sem_count >= 2
    details.append(
        CheckDetail(
            check_name="completion_sync_for_both_channels",
            passed=has_dual_sync,
            expected="Synchronization mechanism for both channel completions",
            actual=f"semaphore references={sem_count}",
            check_type="constraint",
        )
    )

    # Check 4: Verification of both destination buffers
    has_verify = generated_code.count("memcmp") >= 1 or (
        scoped_contains(generated_code, 'OK', scope='code_only') and scoped_contains(generated_code, 'DMA', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="both_buffers_verified",
            passed=has_verify,
            expected="DMA output verified (memcmp or success message)",
            actual="present" if has_verify else "missing verification",
            check_type="constraint",
        )
    )

    # Check 5: device_is_ready check
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_is_ready_check",
            passed=has_ready,
            expected="device_is_ready() called before DMA operations",
            actual="present" if has_ready else "missing",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
