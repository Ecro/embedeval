"""Behavioral checks for DMA memory-to-memory transfer."""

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
    """Validate DMA behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Source and destination buffers are separate
    # (LLM failure: using same buffer for src and dst)
    has_src = any(
        p in generated_code for p in ["src_buf", "source_buf", "src_data"]
    )
    has_dst = any(
        p in generated_code for p in ["dst_buf", "dest_buf", "dst_data"]
    )
    details.append(
        CheckDetail(
            check_name="separate_src_dst_buffers",
            passed=has_src and has_dst,
            expected="Separate source and destination buffers",
            actual=f"src={has_src}, dst={has_dst}",
            check_type="constraint",
        )
    )

    # Check 2: MEMORY_TO_MEMORY direction set
    has_m2m = scoped_contains(generated_code, 'MEMORY_TO_MEMORY', scope='code_only')
    details.append(
        CheckDetail(
            check_name="memory_to_memory_direction",
            passed=has_m2m,
            expected="channel_direction = MEMORY_TO_MEMORY",
            actual="present" if has_m2m else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: dma_config before dma_start (correct ordering)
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

    # Check 4: Completion synchronization (semaphore, callback, or polling)
    has_sync = any(
        p in generated_code
        for p in [
            "k_sem_take",
            "k_sem_give",
            "dma_callback",
            "k_poll",
            "k_event",
        ]
    )
    details.append(
        CheckDetail(
            check_name="completion_synchronization",
            passed=has_sync,
            expected="DMA completion synchronization mechanism",
            actual="present" if has_sync else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Block size > 0 (LLM failure: zero-size transfer)
    has_block_size = scoped_contains(generated_code, 'block_size', scope='code_only')
    details.append(
        CheckDetail(
            check_name="block_size_set",
            passed=has_block_size,
            expected="block_size configured in block config",
            actual="present" if has_block_size else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: Error handling for dma_config/dma_start
    has_error_check = scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dma_error_handling",
            passed=has_error_check,
            expected="Error checking for DMA API return values",
            actual="present" if has_error_check else "missing",
            check_type="constraint",
        )
    )

    # Check 7: Device ready check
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

    # Safety: every DMA call's result is checked (prompt: handle errors at each step)
    cfg_ok, cfg_n = _all_results_checked(generated_code, ["dma_config", "dma_configure"])
    details.append(CheckDetail(
        check_name="dma_config_result_checked",
        passed=cfg_ok and cfg_n > 0,
        expected="dma_config() return value checked before starting",
        actual=f"{cfg_n} call(s), checked={cfg_ok}",
        check_type="constraint",
    ))
    start_ok, start_n = _all_results_checked(generated_code, ["dma_start"])
    details.append(CheckDetail(
        check_name="dma_start_result_checked",
        passed=start_ok and start_n > 0,
        expected="dma_start() return value checked",
        actual=f"{start_n} call(s), checked={start_ok}",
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

    # Safety: verification covers the whole 64-byte buffer
    short = _short_memcmp(generated_code, 64)
    details.append(CheckDetail(
        check_name="verify_covers_whole_buffer",
        passed=not short,
        expected="memcmp over all 64 transferred bytes",
        actual="ok" if not short else f"memcmp length {short}",
        check_type="constraint",
    ))

    return details
