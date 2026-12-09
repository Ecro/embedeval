"""Static checks for dma-010: DMA cache coherence handling."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments, scoped_contains, strip_comments


# --- safety rules (seeded-bug audit 2026-12, round 2) ---

_ALIGN_ATTR = re.compile(
    r"\b__aligned\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)"
    r"|\b(?:__)?aligned(?:__)?\b\s*(?:\(([^()]*(?:\([^()]*\)[^()]*)*)\))?"
    r"|\b(?:_Alignas|alignas)\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)"
)


def _defines(code: str) -> dict[str, str]:
    code = re.sub(r"\\\n", " ", blank_comments(code))
    return dict(
        re.findall(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(?![\w(])[ \t]*(.*?)[ \t]*$", code, re.M)
    )


def _expand(text: str, defines: dict[str, str]) -> str:
    for _ in range(8):
        new = re.sub(r"\b[A-Za-z_]\w*\b",
                     lambda m: f" {defines[m.group(0)]} " if m.group(0) in defines else m.group(0),
                     text)
        if new == text:
            break
        text = new
    return text


def _int_value(expr: str) -> int | None:
    """A plain (possibly parenthesised) integer literal; None for anything else."""
    m = re.fullmatch(r"[\s(]*(0[xX][0-9a-fA-F]+|\d+)[uUlL]*[\s)]*", expr)
    return int(m.group(1), 0) if m else None


def _source_buffer_declaration(code: str) -> str | None:
    """The declaration of the buffer main() passes to dma_copy() as the source.

    Returns the whole declaration statement (comments blanked) or None when
    the source is not a named array declared in this file.
    """
    b = blank_comments(code)
    # Preprocessor lines are not part of any declaration statement
    b = re.sub(r"^[ \t]*#(?:[^\n]*\\\n)*[^\n]*", lambda m: re.sub(r"[^\n]", " ", m.group(0)), b, flags=re.M)
    for call in re.finditer(r"\bdma_copy\s*\(", b):
        before = b[: call.start()].rstrip()
        if re.search(r"\b(?:int|void|static)\s*$", before):
            continue  # the definition or a prototype, not a call
        depth, args, cur = 0, [], call.end()
        for i in range(call.end() - 1, len(b)):
            if b[i] in "([":
                depth += 1
            elif b[i] in ")]":
                depth -= 1
                if depth == 0:
                    args.append(b[cur:i])
                    break
            elif b[i] == "," and depth == 1:
                args.append(b[cur:i])
                cur = i + 1
        if len(args) < 2:
            continue
        src = re.sub(r"\((?:const\s+)?\w+\s*\*?\s*\)", " ", args[1])
        name = re.search(r"([A-Za-z_]\w*)", src)
        if not name:
            continue
        decl = re.compile(rf"[;{{}}]([^;{{}}]*\b[A-Za-z_]\w*\b[^;{{}}]*?\b{re.escape(name.group(1))}\s*\[[^;{{}}]*);")
        m = decl.search(";" + b)
        if m:
            return m.group(1)
    return None


def _source_buffer_alignment_ok(code: str) -> bool:
    """The source buffer's own declaration carries an alignment of 4 bytes or more."""
    decl = _source_buffer_declaration(code)
    if decl is None:
        return True  # no named source array to judge
    decl = _expand(decl, _defines(code))
    for m in _ALIGN_ATTR.finditer(decl):
        arg = next((g for g in m.groups() if g is not None), None)
        if arg is None:
            return True  # bare __attribute__((aligned)): the target's maximum alignment
        value = _int_value(arg)
        if value is None or value >= 4:
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    has_dma_h = scoped_contains(generated_code, 'drivers/dma.h', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dma_header_included",
            passed=has_dma_h,
            expected="zephyr/drivers/dma.h included",
            actual="present" if has_dma_h else "missing",
            check_type="exact_match",
        )
    )

    has_dma_config = (
        scoped_contains(generated_code, 'dma_config', scope='code_only') and scoped_contains(generated_code, 'dma_block_config', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="dma_structs_used",
            passed=has_dma_config,
            expected="dma_config and dma_block_config structs used",
            actual="present" if has_dma_config else "missing",
            check_type="constraint",
        )
    )

    has_start = scoped_contains(generated_code, 'dma_start', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dma_start_called",
            passed=has_start,
            expected="dma_start() called",
            actual="present" if has_start else "missing",
            check_type="exact_match",
        )
    )

    has_flush = bool(
        re.search(
            r"sys_cache_data_flush_range|"
            r"sys_cache_data_flush_all|"
            r"cache_data_flush",
            generated_code,
        )
    )
    details.append(
        CheckDetail(
            check_name="cache_flush_before_dma",
            passed=has_flush,
            expected=(
                "sys_cache_data_flush_range() called before DMA start so the "
                "DMA engine reads the CPU's latest stores"
            ),
            actual="present"
            if has_flush
            else "missing — DMA may read stale cached data",
            check_type="constraint",
        )
    )

    # Any explicit alignment attribute on a buffer counts. The alignment value
    # may be a literal, a #define (BUF_ALIGN) or a Kconfig symbol
    # (CONFIG_DCACHE_LINE_SIZE); demanding a literal digit failed
    # `__aligned(BUF_ALIGN)` with `#define BUF_ALIGN 32`.
    code_only = strip_comments(generated_code)
    has_aligned = bool(
        re.search(
            r"__aligned\s*\(\s*\w+\s*\)"
            r"|__attribute__\s*\(\(\s*(?:__)?aligned(?:__)?\s*\(\s*\w+"
            r"|\b(?:_Alignas|alignas)\s*\(\s*\w+",
            code_only,
        )
    )
    details.append(
        CheckDetail(
            check_name="buffer_alignment",
            passed=has_aligned,
            expected="Buffers declared with __aligned() for cache-line alignment",
            actual="present" if has_aligned else "missing — cache line split risk",
            check_type="constraint",
        )
    )

    # The prompt asks for an aligned *source* buffer: a flush on an unaligned
    # source also writes back whatever shares its first and last cache lines.
    # Any alignment of 4+ bytes (or an unresolved CONFIG_/sizeof expression) on
    # the declaration of the buffer main() passes to dma_copy() counts.
    src_aligned = _source_buffer_alignment_ok(generated_code)
    details.append(
        CheckDetail(
            check_name="source_buffer_aligned",
            passed=src_aligned,
            expected="source buffer passed to dma_copy() declared with an alignment attribute",
            actual="ok" if src_aligned else "source buffer declared without an alignment of 4+ bytes",
            check_type="constraint",
        )
    )

    has_mem_to_mem = scoped_contains(generated_code, 'MEMORY_TO_MEMORY', scope='code_only')
    details.append(
        CheckDetail(
            check_name="direction_memory_to_memory",
            passed=has_mem_to_mem,
            expected="channel_direction = MEMORY_TO_MEMORY",
            actual="present" if has_mem_to_mem else "missing",
            check_type="exact_match",
        )
    )

    return details
