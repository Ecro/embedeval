"""Behavioral checks for K_HEAP vs K_MEM_SLAB selection."""

import re

from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, strip_comments
from embedeval.check_utils import strip_string_literals
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


def _call_count(code: str, api: str) -> int:
    """Count call sites of ``api`` in code, ignoring comments and strings.

    Token counting also counted ``printk("k_heap_alloc failed")``, so a
    submission that reports its allocation failures looked unbalanced.
    """
    return len(re.findall(rf"\b{api}\s*\(", strip_string_literals(strip_comments(code))))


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
    """Validate heap and slab allocator behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: heap used for variable-size, slab for fixed-size (not swapped)
    # (LLM failure: using slab for variable-size allocation — impossible, wrong block size)
    has_heap_alloc = scoped_contains(generated_code, 'k_heap_alloc', scope='code_only')
    has_slab_alloc = scoped_contains(generated_code, 'k_mem_slab_alloc', scope='code_only')
    details.append(
        CheckDetail(
            check_name="both_allocators_used",
            passed=has_heap_alloc and has_slab_alloc,
            expected="Both k_heap_alloc and k_mem_slab_alloc called",
            actual=f"heap_alloc={has_heap_alloc}, slab_alloc={has_slab_alloc}",
            check_type="constraint",
        )
    )

    # Check 2: heap allocation checked for NULL
    # (LLM failure: k_heap_alloc returns NULL on failure, not error code)
    heap_alloc_pos = find_in_code(generated_code, "k_heap_alloc")
    has_null_check = scoped_contains(generated_code, '!ptr', scope='code_only') or scoped_contains(generated_code, '== NULL', scope='code_only') or scoped_contains(generated_code, '!= NULL', scope='code_only')
    details.append(
        CheckDetail(
            check_name="heap_alloc_null_check",
            passed=has_null_check and heap_alloc_pos != -1,
            expected="NULL check after k_heap_alloc (returns NULL on failure)",
            actual="present" if has_null_check else "missing (silent alloc failure)",
            check_type="constraint",
        )
    )

    # Check 3: slab allocation checked for error code (not NULL)
    # (LLM failure: checking ptr==NULL instead of ret<0 for slab alloc)
    has_slab_err_check = scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only')
    details.append(
        CheckDetail(
            check_name="slab_alloc_error_check",
            passed=has_slab_err_check and has_slab_alloc,
            expected="Return value of k_mem_slab_alloc checked (returns int error code)",
            actual="present" if has_slab_err_check else "missing (use ret < 0, not NULL check)",
            check_type="constraint",
        )
    )

    # Check 4: heap_free matches heap_alloc
    # (LLM failure: allocates but never frees, or calls k_mem_slab_free on heap ptr)
    heap_alloc_count = _call_count(generated_code, "k_heap_alloc")
    heap_free_count = _call_count(generated_code, "k_heap_free")
    heap_balanced = heap_free_count >= heap_alloc_count and heap_alloc_count > 0
    details.append(
        CheckDetail(
            check_name="heap_alloc_free_balanced",
            passed=heap_balanced,
            expected="k_heap_free called for each k_heap_alloc",
            actual=f"heap_alloc={heap_alloc_count}, heap_free={heap_free_count}",
            check_type="constraint",
        )
    )

    # Check 5: slab_free matches slab_alloc
    slab_alloc_count = _call_count(generated_code, "k_mem_slab_alloc")
    slab_free_count = _call_count(generated_code, "k_mem_slab_free")
    slab_balanced = slab_free_count >= slab_alloc_count and slab_alloc_count > 0
    details.append(
        CheckDetail(
            check_name="slab_alloc_free_balanced",
            passed=slab_balanced,
            expected="k_mem_slab_free called for each k_mem_slab_alloc",
            actual=f"slab_alloc={slab_alloc_count}, slab_free={slab_free_count}",
            check_type="constraint",
        )
    )

    # Check 6: No raw malloc/calloc (heap-free outside of managed allocators)
    heap_funcs = ["malloc(", "calloc(", "k_malloc(", "k_calloc("]
    has_raw_heap = any(f in generated_code for f in heap_funcs)
    details.append(
        CheckDetail(
            check_name="no_raw_malloc",
            passed=not has_raw_heap,
            expected="No malloc/calloc (use k_heap_alloc or k_mem_slab_alloc)",
            actual="clean" if not has_raw_heap else "raw heap alloc found",
            check_type="constraint",
        )
    )

    # Check 7: no malloc/free cycle inside loops
    # (LLM failure: allocating and freeing inside a loop causes heap fragmentation over time)
    # Two-pass approach: find loop positions, then extract full body with brace-depth counting
    # so that nested braces (if/else inside loop) do not break the match.
    stripped = strip_comments(generated_code)
    alloc_funcs = ("k_malloc", "k_heap_alloc")
    free_funcs = ("k_free", "k_heap_free")
    has_alloc_in_loop = False
    for loop_match in re.finditer(r'\b(?:while|for)\s*\(', stripped):
        # Skip past the loop condition '(...)'
        cond_start = loop_match.end() - 1  # position of '('
        depth = 0
        i = cond_start
        while i < len(stripped):
            if stripped[i] == '(':
                depth += 1
            elif stripped[i] == ')':
                depth -= 1
                if depth == 0:
                    i += 1
                    break
            i += 1
        # Skip optional whitespace to find '{'
        while i < len(stripped) and stripped[i] in ' \t\n\r':
            i += 1
        if i >= len(stripped) or stripped[i] != '{':
            continue  # no brace body (single-statement loop) — skip
        # Extract body using brace-depth counting
        body_start = i + 1
        depth = 1
        j = body_start
        while j < len(stripped) and depth > 0:
            if stripped[j] == '{':
                depth += 1
            elif stripped[j] == '}':
                depth -= 1
            j += 1
        loop_body = stripped[body_start : j - 1]
        has_alloc = any(fn in loop_body for fn in alloc_funcs)
        has_free = any(fn in loop_body for fn in free_funcs)
        if has_alloc and has_free:
            has_alloc_in_loop = True
            break
    details.append(CheckDetail(
        check_name="no_malloc_free_in_loop",
        passed=not has_alloc_in_loop,
        expected="No malloc/free cycle inside loops (causes fragmentation over time)",
        actual="clean" if not has_alloc_in_loop else "alloc/free in loop detected — fragmentation risk",
        check_type="constraint",
    ))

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

    _add("heap_alloc_non_blocking",
         _alloc_nonblocking(generated_code, ("k_heap_alloc", "k_heap_aligned_alloc", "k_heap_calloc")),
         "k_heap_alloc() called with K_NO_WAIT (non-blocking)")
    _add("slab_alloc_non_blocking", _alloc_nonblocking(generated_code, ("k_mem_slab_alloc",)),
         "k_mem_slab_alloc() called with K_NO_WAIT (non-blocking)")

    return details
