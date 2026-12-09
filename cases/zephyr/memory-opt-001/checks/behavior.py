"""Behavioral checks for memory slab allocation."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    has_error_check,
    strip_comments,
)
from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail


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

def _fl_sites(b: str, name: str) -> list[int]:
    sites = []
    for m in re.finditer(rf"\b{re.escape(name)}\s*\(", b):
        prev = re.search(r"(\w+|\S)\s*$", b[: m.start()])
        tok = prev.group(1) if prev else ""
        if tok == "*" or (re.fullmatch(r"\w+", tok) and tok not in ("return", "else", "do", "case")):
            continue  # definition / prototype
        sites.append(m.start())
    return sites


_NO_WAIT = {"K_NO_WAIT", "K_MSEC(0)", "K_USEC(0)", "K_NSEC(0)", "K_TICKS(0)", "K_SECONDS(0)", "Z_TIMEOUT_NO_WAIT"}


def _alloc_nonblocking(code: str, apis: tuple) -> bool:
    """Every call of the allocators passes a no-wait timeout (last argument)."""
    b = _fl_blank(code)
    for api in apis:
        for s in _fl_sites(b, api):
            op = b.index("(", s)
            args = b[op + 1: _fl_close(b, op)]
            depth, last = 0, 0
            for i, ch in enumerate(args):
                depth += {"(": 1, ")": -1}.get(ch, 0)
                if ch == "," and depth == 0:
                    last = i + 1
            arg = re.sub(r"\s+", "", args[last:])
            d = re.search(rf"#define\s+{re.escape(arg)}\s+(.+)", b) if re.fullmatch(r"\w+", arg) else None
            if d:
                arg = re.sub(r"\s+", "", d.group(1))
            if arg.strip("()") not in _NO_WAIT and arg not in _NO_WAIT:
                return False
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate memory slab behavioral properties."""
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # Check 1: alloc before free (correct lifecycle)
    alloc_pos = stripped.find("k_mem_slab_alloc")
    free_pos = stripped.find("k_mem_slab_free")
    order_ok = alloc_pos != -1 and free_pos != -1 and alloc_pos < free_pos
    details.append(
        CheckDetail(
            check_name="alloc_before_free",
            passed=order_ok,
            expected="k_mem_slab_alloc before k_mem_slab_free",
            actual="correct order" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Error handling for alloc failure
    # (LLM failure: not checking if alloc returns NULL/error)
    has_alloc_check = has_error_check(generated_code)
    details.append(
        CheckDetail(
            check_name="alloc_error_check",
            passed=has_alloc_check,
            expected="Return value checked after k_mem_slab_alloc",
            actual="present" if has_alloc_check else "missing",
            check_type="constraint",
        )
    )

    # Check 3: Free called for every alloc path
    # (LLM failure: memory leak on error paths)
    alloc_count = stripped.count("k_mem_slab_alloc")
    free_count = stripped.count("k_mem_slab_free")
    balanced = free_count >= alloc_count and alloc_count > 0
    details.append(
        CheckDetail(
            check_name="balanced_alloc_free",
            passed=balanced,
            expected="At least as many frees as allocs",
            actual=f"alloc={alloc_count}, free={free_count}",
            check_type="constraint",
        )
    )

    # Check 4: No heap usage (reinforced behavioral check)
    heap_funcs = ["malloc(", "calloc(", "k_malloc(", "realloc("]
    has_heap = any(f in stripped for f in heap_funcs)
    details.append(
        CheckDetail(
            check_name="no_heap_behavioral",
            passed=not has_heap,
            expected="Zero heap allocations in entire program",
            actual="heap found" if has_heap else "clean",
            check_type="constraint",
        )
    )

    # Check 5: Block size and count are positive constants
    has_block_size = "BLOCK_SIZE" in stripped or "block_size" in stripped
    details.append(
        CheckDetail(
            check_name="block_size_defined",
            passed=has_block_size,
            expected="Block size defined as named constant",
            actual="present" if has_block_size else "missing",
            check_type="exact_match",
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

    _add("slab_alloc_non_blocking", _alloc_nonblocking(generated_code, ("k_mem_slab_alloc",)),
         "k_mem_slab_alloc() called with K_NO_WAIT (non-blocking)")

    return details
