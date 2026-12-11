"""Behavioral checks for DMA with cache coherency."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import blank_comments
from embedeval.check_utils import function_bodies, ordered_in_call_flow


# --- safety rules (seeded-bug audit 2026-12, round 2) ---


def _blank_noise(code: str) -> str:
    """Comments and string/char literal contents blanked, offsets preserved."""

    def _b(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    code = blank_comments(code)
    code = re.sub(r'"(?:[^"\\\n]|\\.)*"', _b, code)
    return re.sub(r"'(?:[^'\\\n]|\\.)+'", _b, code)


def _close(code: str, open_idx: int) -> int:
    """Index of the bracket closing the one at open_idx (or len(code))."""
    pairs = {"(": ")", "{": "}", "[": "]"}
    want = pairs[code[open_idx]]
    depth = 0
    for i in range(open_idx, len(code)):
        if code[i] == code[open_idx]:
            depth += 1
        elif code[i] == want:
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _call_args(code: str, open_paren: int) -> list[str]:
    """Top-level comma-separated arguments of the call whose '(' is at open_paren."""
    end = _close(code, open_paren)
    args, depth, cur = [], 0, open_paren + 1
    for i in range(open_paren + 1, end):
        if code[i] in "([{":
            depth += 1
        elif code[i] in ")]}":
            depth -= 1
        elif code[i] == "," and depth == 0:
            args.append(code[cur:i].strip())
            cur = i + 1
    args.append(code[cur:end].strip())
    return args


def _is_fixed_size(expr: str, code: str) -> bool:
    """True when a size argument is a constant: a number, a #define of one, or sizeof()."""
    expr = expr.strip()
    if re.fullmatch(r"sizeof\s*\(?[^()]*\)?", expr):
        return True
    defines = dict(
        re.findall(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(?![\w(])[ \t]+(.+?)[ \t]*$",
                   blank_comments(code), re.M)
    )
    for _ in range(8):
        new = re.sub(r"\b[A-Za-z_]\w*\b",
                     lambda m: f"({defines[m.group(0)]})" if m.group(0) in defines else m.group(0),
                     expr)
        if new == expr:
            break
        expr = new
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", expr)
    expr = re.sub(r"0[xX][0-9a-fA-F]+", "1", expr)
    return bool(re.fullmatch(r"[\s\d+\-*/()]+", expr))


_CACHE_APIS = (
    "sys_cache_data_flush_range",
    "sys_cache_data_invd_range",
    "sys_cache_data_flush_and_invd_range",
)
_CALL_NAME = re.compile(r"\b(\w+)\s*\(")


def _reaches(
    bodies: dict[str, str], name: str, targets: tuple[str, ...], depth: int = 2
) -> bool:
    """True when calling ``name`` reaches one of ``targets`` (helpers followed)."""
    if name in targets:
        return True
    if depth <= 0 or name not in bodies:
        return False
    return any(
        _reaches(bodies, m.group(1), targets, depth - 1)
        for m in _CALL_NAME.finditer(bodies[name])
        if m.group(1) != name
    )


def _dst_maintained_before_start(code: str) -> bool | None:
    """dma_copy() cleans or invalidates its destination before it starts the DMA.

    Any of flush / invalidate / flush-and-invalidate on dst is enough: each
    leaves no dirty dst line that a later eviction could write back over what
    the DMA wrote (the post-DMA invalidate then drops clean stale lines). The
    call may go through a helper; it must name dma_copy's dst parameter.
    None when there is no dma_copy() to inspect.
    """
    b = _blank_noise(code)
    sig = re.search(
        r"\bdma_copy\s*\(\s*(?:const\s+)?\w+\s*\*\s*(\w+)\s*,[^;{)]*\)\s*\{", b
    )
    if not sig:
        return None
    dst = sig.group(1)
    bodies = dict(function_bodies(b))
    body = bodies.get("dma_copy", "")
    calls = list(_CALL_NAME.finditer(body))
    start = next(
        (m.start() for m in calls if _reaches(bodies, m.group(1), ("dma_start",))), -1
    )
    if start == -1:
        return False
    for m in calls:
        if m.start() >= start or m.group(1) == "dma_copy":
            continue
        if not _reaches(bodies, m.group(1), _CACHE_APIS):
            continue
        args = _call_args(body, m.end() - 1)
        if m.group(1) in _CACHE_APIS:
            args = args[:1]
        if any(re.search(rf"\b{re.escape(dst)}\b", a) for a in args):
            return True
    return False


_CACHE_RANGE_CALL = re.compile(
    r"\bsys_cache_data_(?:flush|invd|flush_and_invd)_range\s*\("
)


def _fixed_size_cache_ops_in_dma_copy(code: str) -> list[str]:
    """Size arguments of dma_copy()'s cache range calls that ignore the length.

    dma_copy() is called with buffers of any size up to 256 bytes, so its
    flush/invalidate must cover the length it was given, not a constant. A call
    inside a loop (walking the range line by line) is exempt.
    """
    b = _blank_noise(code)
    m = re.search(r"\bdma_copy\s*\([^;{)]*\)\s*\{", b)
    if not m:
        return []
    body = b[m.end() - 1 : _close(b, m.end() - 1) + 1]
    loops = []
    for lm in re.finditer(r"\b(?:for|while)\s*\(", body):
        after = _close(body, lm.end() - 1) + 1
        brace = re.match(r"\s*\{", body[after:])
        if brace:
            ob = after + brace.end() - 1
            loops.append((ob, _close(body, ob)))
        else:
            loops.append((after, body.find(";", after)))
    bad = []
    for c in _CACHE_RANGE_CALL.finditer(body):
        if any(s < c.start() < e for s, e in loops):
            continue
        args = _call_args(body, c.end() - 1)
        if len(args) >= 2 and _is_fixed_size(args[1], code):
            bad.append(args[1])
    return bad


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA cache coherency behavioral properties and domain invariants."""
    details: list[CheckDetail] = []

    # Check 1: Cache flush on source before DMA start
    # (call order through helpers, not whole-file offsets)
    flush_before_start = ordered_in_call_flow(
        generated_code,
        ["sys_cache_data_flush_range", "sys_cache_data_flush_and_invd_range"],
        ["dma_start"],
    )
    details.append(
        CheckDetail(
            check_name="flush_before_dma_start",
            passed=flush_before_start,
            expected="sys_cache_data_flush_range() called before dma_start()",
            actual="correct order" if flush_before_start else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 2: Cache invalidate on destination before DMA start (pre-invalidate)
    # Find the FIRST occurrence of invd_range; it should appear before dma_start
    # flush_and_invd also invalidates: it writes back dirty lines first, which
    # keeps a later eviction from overwriting what the DMA wrote
    # keeps a later eviction from overwriting what the DMA wrote. A plain
    # flush (clean) of dst before the start does the same job.
    pre_invd_ok = _dst_maintained_before_start(generated_code)
    if pre_invd_ok is None:  # no dma_copy(): fall back to call order
        pre_invd_ok = ordered_in_call_flow(
            generated_code,
            ["sys_cache_data_invd_range", "sys_cache_data_flush_and_invd_range"],
            ["dma_start"],
        )
    details.append(
        CheckDetail(
            check_name="pre_invalidate_dst_before_dma",
            passed=pre_invd_ok,
            expected=(
                "dst invalidated or cleaned before dma_start() so no dirty"
                " line is written back over the DMA data"
            ),
            actual="correct order" if pre_invd_ok else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 3: Cache invalidate on destination AFTER DMA completes (post-invalidate)
    # There should be a second invd_range call after the semaphore take
    # (call order through helpers: an invalidate helper defined above the
    # function that waits is still called after the wait)
    post_invd_ok = ordered_in_call_flow(
        generated_code,
        ["k_sem_take"],
        ["sys_cache_data_invd_range"],
        second_anywhere_after=True,
    )
    details.append(
        CheckDetail(
            check_name="post_invalidate_dst_after_dma",
            passed=post_invd_ok,
            expected="sys_cache_data_invd_range() on dst after DMA completion for CPU read",
            actual="correct order" if post_invd_ok else "missing or wrong order - CPU may read stale data",
            check_type="constraint",
        )
    )

    # Check 4: dma_config before dma_start
    order_ok = ordered_in_call_flow(generated_code, ["dma_config"], ["dma_start"])
    details.append(
        CheckDetail(
            check_name="config_before_start",
            passed=order_ok,
            expected="dma_config() called before dma_start()",
            actual="correct order" if order_ok else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 5: Buffer alignment specified for destination
    has_aligned = scoped_contains(generated_code, '__aligned', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dst_buffer_cache_line_aligned",
            passed=has_aligned,
            expected="Destination buffer aligned to cache line size with __aligned()",
            actual="present" if has_aligned else "missing - unaligned buffer may cause partial cache line issues",
            check_type="constraint",
        )
    )

    # Check 6: Completion synchronization and verification
    has_sync = scoped_contains(generated_code, 'k_sem_take', scope='code_only')
    has_verify = scoped_contains(generated_code, 'memcmp', scope='code_only') or scoped_contains(generated_code, 'DMA verify', scope='code_only') or scoped_contains(generated_code, 'DMA OK', scope='code_only')
    details.append(
        CheckDetail(
            check_name="sync_and_verify",
            passed=has_sync and has_verify,
            expected="Completion semaphore wait and memcmp verification",
            actual=f"sync={has_sync}, verify={has_verify}",
            check_type="constraint",
        )
    )

    # Check 7: dma_copy() takes buffers of any length (the hidden tests use up
    # to 256 bytes), so every cache flush/invalidate inside it must cover the
    # length it was given; a constant size leaves the tail with stale lines.
    # (native_sim has no data cache, so the hidden suite cannot see this.)
    fixed = _fixed_size_cache_ops_in_dma_copy(generated_code)
    details.append(
        CheckDetail(
            check_name="cache_ops_cover_transfer_len",
            passed=not fixed,
            expected="cache flush/invalidate in dma_copy() sized by its len argument",
            actual="ok" if not fixed else f"fixed size: {fixed}",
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
