"""Behavioral checks for Zephyr stack overflow detection."""

import re

from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, has_output_call
from embedeval.check_utils import scoped_contains


# --- safety rules (seeded-bug audit 2026-12) ---
# Result-flow helpers: where an API's return value is tested and what the
# branches that test it do. Comments and string literals are blanked first.


def _fl_blank(code: str) -> str:
    def _b(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    code = blank_comments(code)
    code = re.sub(r'"(?:[^"\\\n]|\\.)*"', _b, code)
    return re.sub(r"'(?:[^'\\\n]|\\.)+'", _b, code)

def _fl_close(code: str, open_idx: int, pair: str = "()") -> int:
    depth = 0
    for i in range(open_idx, len(code)):
        if code[i] == pair[0]:
            depth += 1
        elif code[i] == pair[1]:
            depth -= 1
            if depth == 0:
                return i
    return len(code) - 1

_FL_SIG = re.compile(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{]*?\)\s*\{", re.MULTILINE | re.DOTALL)

def _fl_functions(b: str) -> list[tuple[str, int, int]]:
    out = []
    for m in _FL_SIG.finditer(b):
        if m.group(1) in ("if", "while", "for", "switch"):
            continue
        ob = m.end() - 1
        out.append((m.group(1), ob, _fl_close(b, ob, "{}")))
    return out


def _warns_below_threshold(code: str) -> bool:
    """The warning fires when the unused space is BELOW the threshold parameter."""
    b = _fl_blank(code)
    for _name, ob, cb in _fl_functions(b):
        body = b[ob:cb]
        m = re.search(r"\bk_thread_stack_space_get\s*\([^;]*?&\s*(\w+)\s*\)", body)
        if not m:
            continue
        var = m.group(1)
        sig = b[b.rfind("\n", 0, b.rfind("(", 0, ob)) : ob]
        params = set(re.findall(r"(\w+)\s*[,)]", sig))
        cmps = []
        for h in re.finditer(r"\bif\s*\(", body):
            cond = body[h.end(): _fl_close(body, h.end() - 1)]
            for kind, pat in (
                ("below", rf"\b{var}\s*<=?\s*\(?\s*(\w+)|\b(\w+)\s*\)?\s*>=?\s*{var}\b"),
                ("above", rf"\b{var}\s*>=?\s*\(?\s*(\w+)|\b(\w+)\s*\)?\s*<=?\s*{var}\b"),
            ):
                for c in re.finditer(pat, cond):
                    cmps.append((kind, c.group(1) or c.group(2)))
        if any(o in params for _k, o in cmps):
            if any(k == "below" and o in params for k, o in cmps):
                return True
        elif any(k == "below" for k, _o in cmps):
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate stack overflow detection behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: k_thread_stack_space_get API used (not custom canary)
    # (LLM hallucination: implementing custom stack probe instead of using Zephyr API)
    has_api = scoped_contains(generated_code, 'k_thread_stack_space_get', scope='code_only')
    details.append(
        CheckDetail(
            check_name="zephyr_stack_api_used",
            passed=has_api,
            expected="k_thread_stack_space_get() used (correct Zephyr API)",
            actual="present" if has_api else "missing (use k_thread_stack_space_get, not custom probe)",
            check_type="constraint",
        )
    )

    # Check 2: Warning before overflow (proactive check, not post-crash)
    has_warn = has_output_call(generated_code)
    details.append(
        CheckDetail(
            check_name="warning_emitted_on_low_stack",
            passed=has_warn,
            expected="Warning logged when stack is low",
            actual="present" if has_warn else "missing (no warning on low stack)",
            check_type="constraint",
        )
    )

    # Check 3: Threshold comparison before emitting warning
    has_compare = bool(re.search(r'unused\s*[<>]=?\s*\w+|remaining\s*[<>]=?\s*\w+|space\s*[<>]=?\s*\w+', generated_code))
    has_threshold_kw = "threshold" in generated_code.lower() or scoped_contains(generated_code, 'THRESHOLD', scope='code_only')
    details.append(
        CheckDetail(
            check_name="threshold_used_for_comparison",
            passed=has_compare or has_threshold_kw,
            expected="Stack remaining space compared against a threshold value",
            actual="present" if (has_compare or has_threshold_kw) else "missing",
            check_type="constraint",
        )
    )

    # Check 4: CONFIG_THREAD_STACK_INFO enabled (enables the API)
    has_config = scoped_contains(generated_code, 'CONFIG_THREAD_STACK_INFO=y', scope='code_only')
    details.append(
        CheckDetail(
            check_name="config_enables_stack_info_api",
            passed=has_config,
            expected="CONFIG_THREAD_STACK_INFO=y enables k_thread_stack_space_get",
            actual="present" if has_config else "missing Kconfig option",
            check_type="constraint",
        )
    )

    # Check 4b: CONFIG_INIT_STACKS enabled. kernel/thread.c builds
    # k_thread_stack_space_get() only with INIT_STACKS && THREAD_STACK_INFO;
    # without it the call does not link.
    has_init_stacks = bool(
        re.search(r"^\s*CONFIG_INIT_STACKS\s*=\s*y\b", generated_code, re.MULTILINE)
    )
    details.append(
        CheckDetail(
            check_name="config_init_stacks_enabled",
            passed=has_init_stacks,
            expected="CONFIG_INIT_STACKS=y (k_thread_stack_space_get needs it to link)",
            actual="present" if has_init_stacks else "missing Kconfig option",
            check_type="constraint",
        )
    )

    # Check 5: k_current_get() used to get current thread handle
    has_current = scoped_contains(generated_code, 'k_current_get', scope='code_only')
    details.append(
        CheckDetail(
            check_name="k_current_get_for_thread_handle",
            passed=has_current,
            expected="k_current_get() used to get current thread reference",
            actual="present" if has_current else "missing",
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

    # --- safety rules (seeded-bug audit 2026-12) ---
    def _add(name: str, ok: bool, expected: str) -> None:
        details.append(
            CheckDetail(
                check_name=name,
                passed=ok,
                expected=expected,
                actual="ok" if ok else "violated",
                check_type="constraint",
            )
        )

    _add("warns_when_headroom_below_threshold", _warns_below_threshold(generated_code),
         "warning branch is taken when unused stack < warn threshold (not >)")

    # Round 2: "runtime overflow detection" needs a mechanism that actually
    # traps an overflow while the program runs. INIT_STACKS/THREAD_STACK_INFO
    # only let the code *measure* headroom. Any of Zephyr's detectors counts:
    # the stack sentinel, hardware/MPU or built-in stack guards, or the
    # compiler's stack canaries.
    has_detector = bool(
        re.search(
            r"^[ \t]*CONFIG_(?:STACK_SENTINEL|HW_STACK_PROTECTION|MPU_STACK_GUARD"
            r"|BUILTIN_STACK_GUARD|STACK_CANARIES(?:_STRONG|_ALL|_EXPLICIT)?)[ \t]*=[ \t]*y\b",
            generated_code,
            re.MULTILINE,
        )
    )
    _add("runtime_overflow_detection_enabled", has_detector,
         "a runtime stack overflow detector enabled (CONFIG_STACK_SENTINEL, "
         "CONFIG_HW_STACK_PROTECTION or CONFIG_STACK_CANARIES)")

    return details
