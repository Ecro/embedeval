"""Behavioral checks for multi-device PM ordering with rollback."""

import ast
import operator
import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains


_CAST = re.compile(
    r"\(\s*(?:const\s+)?(?:unsigned\s+|signed\s+)?"
    r"(?:int|long|short|char|size_t|ssize_t|u?int(?:8|16|32|64)_t)\s*\)"
)
_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.floordiv,
    ast.FloorDiv: operator.floordiv,
}


def _blank_noise(code: str) -> str:
    """Blank comments and string literals, preserving offsets."""
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: " " * len(m.group(0)), code
    )


def _safe_arith(expr: str) -> int | None:
    """Evaluate an integer expression of literals and + - * / only."""
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return None

    def walk(node: ast.AST) -> int | None:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            val = walk(node.operand)
            return None if val is None else -val
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = walk(node.left), walk(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, (ast.Div, ast.FloorDiv)) and right == 0:
                return None
            return _BIN_OPS[type(node.op)](left, right)
        return None

    return walk(tree)


def _initializer_entries(code: str, name: str) -> int | None:
    """Number of top-level entries in the brace initializer of array ``name``."""
    match = re.search(rf"\b{re.escape(name)}\s*\[[^\]]*\]\s*=\s*\{{", code)
    if not match:
        return None
    depth, items, current = 1, 0, ""
    for ch in code[match.end() :]:
        if ch in "{(":
            depth += 1
        elif ch in "})":
            depth -= 1
            if depth == 0:
                break
        if ch == "," and depth == 1:
            items += bool(current.strip())
            current = ""
        else:
            current += ch
    return items + bool(current.strip())


def _enum_values(code: str) -> dict[str, int]:
    """Map every enumerator to its value (implicit values counted up)."""
    values: dict[str, int] = {}
    for body in re.findall(r"\benum\b\s*\w*\s*\{([^}]*)\}", code):
        nxt = 0
        for item in body.split(","):
            item = item.strip()
            if not item:
                continue
            name, _, rhs = item.partition("=")
            name = name.strip()
            if rhs.strip():
                val = _int_value(code, rhs, 0, values)
                if val is None:
                    break
                nxt = val
            values[name] = nxt
            nxt += 1
    return values


def _int_value(
    code: str, expr: str, depth: int = 0, enums: dict[str, int] | None = None
) -> int | None:
    """Integer value of a C expression: literals, #defines, enums, ARRAY_SIZE."""
    if depth > 5:
        return None
    if enums is None:
        enums = _enum_values(code)
    expr = _CAST.sub(" ", expr)

    def array_size(m: "re.Match[str]") -> str:
        n = _initializer_entries(code, m.group(1))
        return str(n) if n is not None else "_unresolved_"

    expr = re.sub(r"\bARRAY_SIZE\s*\(\s*(\w+)\s*\)", array_size, expr)
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]*\b", lambda m: str(int(m.group(1), 0)), expr)

    def ident(m: "re.Match[str]") -> str:
        name = m.group(0)
        if name in enums:
            return str(enums[name])
        define = re.search(rf"^\s*#\s*define\s+{name}\s+(.+)$", code, re.MULTILINE)
        if define:
            val = _int_value(code, define.group(1), depth + 1, enums)
            if val is not None:
                return str(val)
        return "_unresolved_"

    expr = re.sub(r"\b[A-Za-z_]\w*\b", ident, expr)
    if "_unresolved_" in expr:
        return None
    return _safe_arith(expr)


def _suspend_loop_trips(blanked: str, site: int) -> int | None:
    """Trip count of the innermost for-loop around ``site`` (None if unknown).

    ``blanked`` is the source with comments and strings blanked.

    When the call indexes an array (``devs[i]``, ``tbl[i].dev``), the trip
    count is capped at that array's entry count.
    """
    best: tuple[int, int, str] | None = None
    for match in re.finditer(r"\bfor\s*\(", blanked):
        pos, depth = match.end(), 1
        while pos < len(blanked) and depth:
            depth += {"(": 1, ")": -1}.get(blanked[pos], 0)
            pos += 1
        header = blanked[match.end() : pos - 1]
        rest = pos
        while rest < len(blanked) and blanked[rest].isspace():
            rest += 1
        if rest < len(blanked) and blanked[rest] == "{":
            depth, end = 0, len(blanked)
            for i in range(rest, len(blanked)):
                depth += {"{": 1, "}": -1}.get(blanked[i], 0)
                if depth == 0:
                    end = i
                    break
        else:
            end = blanked.find(";", rest)
        if rest <= site <= end and (best is None or rest > best[0]):
            best = (rest, end, header)
    if best is None:
        return None
    parts = best[2].split(";")
    if len(parts) != 3:
        return None
    init = re.search(r"(\w+)\s*=\s*(.+)$", parts[0].strip(), re.DOTALL)
    if not init:
        return None
    var = init.group(1)
    cond = re.fullmatch(
        rf"\s*{var}\s*(<=|<|>=|>|!=)\s*(.+?)\s*", parts[1], re.DOTALL
    )
    if not cond:
        return None
    start = _int_value(blanked, init.group(2))
    bound = _int_value(blanked, cond.group(2))
    if start is None or bound is None:
        return None
    step = parts[2]
    if re.search(rf"{var}\s*\+\+|\+\+\s*{var}|{var}\s*\+=\s*1\b", step):
        span = {"<": bound - start, "!=": bound - start, "<=": bound - start + 1}
    elif re.search(rf"{var}\s*--|--\s*{var}|{var}\s*-=\s*1\b", step):
        span = {">": start - bound, "!=": start - bound, ">=": start - bound + 1}
    else:
        return None
    trips = span.get(cond.group(1))
    if trips is None:
        return None
    trips = max(trips, 0)
    call_end = blanked.find(";", site)
    indexed = re.search(r"\b(\w+)\s*\[", blanked[site:call_end])
    if indexed:
        entries = _initializer_entries(blanked, indexed.group(1))
        if entries is not None:
            trips = min(trips, entries)
    return trips


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate multi-device PM ordering and rollback behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Three devices referenced
    # (LLM failure: only two devices, missing the third dependency level)
    device_refs = len(
        set(re.findall(r"\bdev_[a-zA-Z]\b", generated_code))
    )
    has_three_devices = device_refs >= 3
    details.append(
        CheckDetail(
            check_name="three_devices_referenced",
            passed=has_three_devices,
            expected="Three devices referenced (dev_a, dev_b, dev_c or similar)",
            actual=f"device_refs={device_refs}",
            check_type="constraint",
        )
    )

    # Check 2: Suspend called for all three devices
    # (LLM failure: suspending only two of the three devices)
    # Three explicit calls and one loop over the devices are equally correct.
    # The loop form is judged by its trip count, worked out from the loop
    # header with #defines, enum constants and ARRAY_SIZE() resolved: a
    # descending `for (i = N - 1; i >= 0; i--)` over a table of structs, or
    # `for (i = IDX_C; i >= IDX_A; i--)` through a lookup helper, is as good
    # as an ascending `i < 3`. A loop that runs twice, or one that indexes a
    # two-entry table, still fails.
    blanked = _blank_noise(generated_code)
    suspend_sites = [
        m.start()
        for m in re.finditer(r"\bpm_device_action_run\s*\(", blanked)
        if "PM_DEVICE_ACTION_SUSPEND" in blanked[m.end() : blanked.find(";", m.end())]
    ]
    suspend_call_count = len(suspend_sites)
    loop_trips = [_suspend_loop_trips(blanked, s) for s in suspend_sites]
    loop_ok = any(t is not None and t >= 3 for t in loop_trips)
    has_suspend_all = suspend_call_count >= 3 or loop_ok
    details.append(
        CheckDetail(
            check_name="all_three_devices_suspended",
            passed=has_suspend_all,
            expected="All three devices suspended (three calls, or a loop over a three-device table)",
            actual=f"suspend_calls={suspend_call_count}, loop_trips={loop_trips}",
            check_type="constraint",
        )
    )

    # Check 3: Resume called for all three devices (not just rollback path)
    # (LLM failure: resume_all only resumes one or two devices)
    resume_call_count = generated_code.count("PM_DEVICE_ACTION_RESUME")
    has_resume_all = resume_call_count >= 3
    details.append(
        CheckDetail(
            check_name="all_three_devices_resumed",
            passed=has_resume_all,
            expected="PM_DEVICE_ACTION_RESUME used >= 3 times (one per device + rollback)",
            actual=f"resume_uses={resume_call_count}",
            check_type="constraint",
        )
    )

    # Check 4: Error handling / rollback present (resume after failed suspend)
    # (LLM failure: no rollback — partial suspend leaves system in inconsistent state)
    has_rollback = bool(
        re.search(
            r"(rollback|roll.back|failed.*resume|resume.*failed|"
            r"if\s*\([^)]*ret[^)]*<\s*0[^)]*\)[^{]*\{[^}]*RESUME)",
            generated_code,
            re.IGNORECASE | re.DOTALL,
        )
    ) or (
        scoped_contains(generated_code, '< 0', scope='code_only')
        and scoped_contains(generated_code, 'PM_DEVICE_ACTION_RESUME', scope='code_only')
        and scoped_contains(generated_code, 'PM_DEVICE_ACTION_SUSPEND', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="rollback_on_failure",
            passed=has_rollback,
            expected="Rollback logic: resume already-suspended devices if a suspend fails",
            actual="present" if has_rollback else "missing (no rollback on partial failure)",
            check_type="constraint",
        )
    )

    # Check 5: State tracking per device checked before resume
    # (LLM failure: resuming devices that were never suspended — ignoring state)
    has_state_check_before_resume = bool(
        re.search(
            r"if\s*\([^)]*suspended[^)]*\)",
            generated_code,
            re.IGNORECASE,
        )
    ) or bool(
        re.search(
            r"if\s*\([^)]*state[^)]*\)",
            generated_code,
            re.IGNORECASE,
        )
    )
    details.append(
        CheckDetail(
            check_name="state_checked_before_resume",
            passed=has_state_check_before_resume,
            expected="Per-device state checked before resuming (no spurious resume)",
            actual="present" if has_state_check_before_resume else "missing",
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
