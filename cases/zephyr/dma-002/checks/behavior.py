"""Behavioral checks for DMA peripheral-to-memory transfer."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code



# --- error-path helpers (2026-12 safety hardening) ---------------------------
_WAIT_APIS = (
    "k_sem_take",
    "k_event_wait",
    "k_event_wait_all",
    "k_poll",
    "k_condvar_wait",
    "k_msgq_get",
    "k_fifo_get",
    "k_queue_get",
)


def _blank_noise(code: str) -> str:
    """Comments and string-literal contents blanked; offsets preserved."""
    # one pass, so "//" inside a string literal is not read as a comment
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|/\*.*?\*/|//[^\n]*',
        lambda m: re.sub(r"[^\n]", " ", m.group(0)),
        code,
        flags=re.S,
    )


def _calls(text: str, api: str) -> list[tuple[int, int, list[str]]]:
    """(start, end-after-')', top-level args) of every call of ``api``."""
    out: list[tuple[int, int, list[str]]] = []
    for m in re.finditer(rf"\b{re.escape(api)}\s*\(", text):
        depth, i, args, cur = 1, m.end(), [], ""
        while i < len(text) and depth:
            ch = text[i]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            if depth == 1 and ch == ",":
                args.append(cur.strip())
                cur = ""
            elif depth:
                cur += ch
            i += 1
        args.append(cur.strip())
        before = text[: m.start()].rstrip()
        prev = re.search(r"(\w+|\S)$", before)
        token = prev.group(1) if prev else ""
        # skip declarations / definitions (``int api(`` / ``*api(``)
        if token == "*" or (
            re.fullmatch(r"[A-Za-z_]\w*", token)
            and token not in ("return", "else", "do", "case")
        ):
            continue
        out.append((m.start(), i, args))
    return out


def _result_checked(text: str, start: int, end: int) -> bool:
    """True when the value returned by the call at ``start..end`` is used.

    Accepts a call inside a condition, an argument to another call or macro
    (``ESP_ERROR_CHECK``-style wrappers, ``__ASSERT``), ``return api(...)``,
    a comparison on the call itself, or assignment to a variable whose next
    use is a read (not an overwrite).
    """
    stmt = max(text.rfind(";", 0, start), text.rfind("{", 0, start),
               text.rfind("}", 0, start))
    prefix = text[stmt + 1 : start].strip()
    suffix_end = text.find(";", end)
    suffix = text[end : suffix_end if suffix_end != -1 else len(text)]
    if re.search(r"\(\s*void\s*\)\s*$", prefix):
        return False
    if re.match(r"(else\s+)?(if|while|switch|return)\b", prefix):
        return True
    if re.search(r"[!<>=]=|[<>?]|&&|\|\|", suffix):
        return True
    if prefix.endswith(("(", ",", "!", "?", ":")):
        return True
    m = re.search(r"([A-Za-z_][\w\.\->\[\]]*)\s*[-+|&]?=$", prefix)
    if not m:
        return False
    var = re.escape(re.split(r"[\.\[]|->", m.group(1))[0])
    full = re.escape(m.group(1))
    nxt = re.search(rf"\b{full}(?!\w)", text[suffix_end + 1 :] if suffix_end != -1 else "")
    if not nxt and full != var:
        nxt = re.search(rf"\b{var}\b", text[suffix_end + 1 :])
    if not nxt:
        return False
    rest = text[suffix_end + 1 + nxt.end() :]
    return not re.match(r"\s*=(?!=)", rest)


def _all_results_checked(code: str, apis: list[str]) -> tuple[bool, int]:
    """(every call site of any api checks its result, number of call sites)."""
    text = _blank_noise(code)
    sites = [s for api in apis for s in _calls(text, api)]
    return all(_result_checked(text, s, e) for s, e, _ in sites), len(sites)


def _bounded_waits(code: str) -> tuple[bool, bool]:
    """(no completion wait uses K_FOREVER, every timed wait's result is used)."""
    text = _blank_noise(code)
    bounded, checked = True, True
    for api in _WAIT_APIS:
        for s, e, args in _calls(text, api):
            timeout = args[-1] if args else ""
            if re.search(r"\bK_FOREVER\b", timeout):
                bounded = False
            elif not re.search(r"\bK_NO_WAIT\b", timeout):
                checked = checked and _result_checked(text, s, e)
    return bounded, checked


def _int_expr(code: str, expr: str) -> int | None:
    """Evaluate an integer expression after resolving ``#define`` macros."""
    defines = dict(re.findall(r"#define\s+(\w+)\s+([^\n]+)", code))
    for _ in range(5):
        expr = re.sub(
            r"\b[A-Za-z_]\w*\b",
            lambda m: f"({defines[m.group(0)]})" if m.group(0) in defines else m.group(0),
            expr,
        )
    expr = re.sub(r"(?<=\d)[uUlL]+\b", "", expr)
    if not re.fullmatch(r"[\d\s\(\)\+\-\*/%xXa-fA-F]*", expr) or re.search(r"[g-wyzG-WYZ]", expr):
        return None
    try:
        return int(eval(expr.replace("/", "//"), {"__builtins__": {}}))  # noqa: S307
    except Exception:
        return None


def _short_memcmp(code: str, minimum: int) -> list[str]:
    """memcmp/bcmp calls whose length resolves to a constant below ``minimum``."""
    text = _blank_noise(code)
    short = []
    for api in ("memcmp", "bcmp"):
        for _s, _e, args in _calls(text, api):
            if len(args) == 3 and "sizeof" not in args[2]:
                n = _int_expr(code, args[2])
                if n is not None and n < minimum:
                    short.append(args[2])
    return short


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA peripheral-to-memory behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: PERIPHERAL_TO_MEMORY direction set (not MEMORY_TO_MEMORY)
    has_p2m = scoped_contains(generated_code, 'PERIPHERAL_TO_MEMORY', scope='code_only')
    has_m2m_wrong = (
        scoped_contains(generated_code, 'MEMORY_TO_MEMORY', scope='code_only')
        and "PERIPHERAL_TO_MEMORY" not in generated_code
    )
    details.append(
        CheckDetail(
            check_name="correct_dma_direction",
            passed=has_p2m and not has_m2m_wrong,
            expected="PERIPHERAL_TO_MEMORY direction, not MEMORY_TO_MEMORY",
            actual="correct" if (has_p2m and not has_m2m_wrong) else "wrong direction or missing",
            check_type="constraint",
        )
    )

    # Check 2: Source address adjustment is NO_CHANGE (peripheral register is fixed)
    has_no_change = bool(re.search(
        r'source_addr_adj\s*=\s*DMA_ADDR_ADJ_NO_CHANGE', generated_code
    )) or scoped_contains(generated_code, 'DMA_ADDR_ADJ_NO_CHANGE', scope='code_only')
    details.append(
        CheckDetail(
            check_name="source_addr_fixed",
            passed=has_no_change,
            expected="source_addr_adj = DMA_ADDR_ADJ_NO_CHANGE for fixed peripheral",
            actual="present" if has_no_change else "missing - peripheral may be incremented",
            check_type="constraint",
        )
    )

    # Check 3: Destination address increments into memory buffer
    has_increment = bool(re.search(
        r'dest_addr_adj\s*=\s*DMA_ADDR_ADJ_INCREMENT', generated_code
    )) or scoped_contains(generated_code, 'DMA_ADDR_ADJ_INCREMENT', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dest_addr_increments",
            passed=has_increment,
            expected="dest_addr_adj = DMA_ADDR_ADJ_INCREMENT for memory buffer",
            actual="present" if has_increment else "missing",
            check_type="constraint",
        )
    )

    # Check 4: Completion synchronization present
    has_sync = any(
        p in generated_code
        for p in ["k_sem_take", "k_sem_give", "dma_callback", "k_poll", "k_event"]
    )
    details.append(
        CheckDetail(
            check_name="completion_synchronization",
            passed=has_sync,
            expected="DMA completion synchronization mechanism present",
            actual="present" if has_sync else "missing",
            check_type="constraint",
        )
    )

    # Check 5: dma_config before dma_start
    config_pos = find_in_code(generated_code, "dma_config(")
    start_pos = find_in_code(generated_code, "dma_start(")
    order_ok = config_pos != -1 and start_pos != -1 and config_pos < start_pos
    details.append(
        CheckDetail(
            check_name="config_before_start",
            passed=order_ok,
            expected="dma_config() called before dma_start()",
            actual="correct order" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 6: device_is_ready() called
    has_ready = scoped_contains(generated_code, 'device_is_ready', scope='code_only')
    details.append(
        CheckDetail(
            check_name="device_ready_check",
            passed=has_ready,
            expected="device_is_ready() before DMA operations",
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

    # Safety: completion wait is bounded and a timeout is handled
    bounded, wait_checked = _bounded_waits(generated_code)
    details.append(CheckDetail(
        check_name="completion_wait_bounded",
        passed=bounded,
        expected="completion wait uses a finite timeout (not K_FOREVER)",
        actual="bounded" if bounded else "K_FOREVER wait",
        check_type="constraint",
    ))
    details.append(CheckDetail(
        check_name="completion_timeout_handled",
        passed=wait_checked,
        expected="result of the timed completion wait is checked",
        actual="checked" if wait_checked else "wait result ignored",
        check_type="constraint",
    ))

    return details
