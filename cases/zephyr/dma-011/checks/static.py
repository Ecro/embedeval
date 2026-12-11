"""Static checks for dma-011: scatter-gather linked block descriptors."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import (
    extract_numeric,
    resolve_define,
    scoped_contains,
    strip_comments,
)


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

    code = strip_comments(generated_code)

    # Three block descriptors: three separate dma_block_config objects, or one
    # array of them whose length resolves to >= 3 (literal or #define).
    named_cfgs = re.findall(
        r"struct\s+dma_block_config\s+\w+\s*(?=[=;,])", code
    )
    array_lens = [
        int(n) if n.isdigit() else resolve_define(code, n)
        for n in re.findall(
            r"struct\s+dma_block_config\s+\w+\s*\[\s*(\w+)\s*\]", code
        )
    ]
    max_array = max((n for n in array_lens if n is not None), default=0)
    three_cfgs = len(named_cfgs) >= 3 or max_array >= 3
    details.append(
        CheckDetail(
            check_name="three_block_configs",
            passed=three_cfgs,
            expected=">=3 dma_block_config descriptors (separate structs or an array of >=3)",
            actual=f"{len(named_cfgs)} named, largest array {max_array}",
            check_type="constraint",
        )
    )

    # Descriptors chained through next_block: either >=2 explicit links to
    # another descriptor, or a link assigned inside a loop over an array
    # (blocks[i].next_block = &blocks[i + 1] / blocks + i + 1). Explicit links
    # are counted in designated initialisers (`{ .next_block = &blk_c }`),
    # member assignments (`blk_b.next_block = &blk_c;`), and at the call
    # sites of a helper that stores its parameter (`blk->next_block = next;`
    # called with `&blk_b`).
    explicit_links = _explicit_links(code)
    # The indexed link must sit inside a loop body, not merely after a loop.
    in_loop = any(
        _inside_loop(code, m.start())
        for m in re.finditer(
            r"(?:\.|->)\s*next_block\s*=[^;]*?(?:&\s*\w+\s*\[|\b\w+\s*\+\s*\w)",
            code,
        )
    )
    linked = len(explicit_links) >= 2 or in_loop
    details.append(
        CheckDetail(
            check_name="blocks_linked",
            passed=linked,
            expected=">=2 next_block links, or next_block chained in a loop over an array",
            actual=(
                f"{len(explicit_links)} explicit link(s)"
                + (", chained in loop" if in_loop else "")
            ),
            check_type="constraint",
        )
    )

    # Exactly one dma_start call — single scatter-gather request
    start_count = len(re.findall(r"\bdma_start\s*\(", code))
    details.append(
        CheckDetail(
            check_name="single_dma_start",
            passed=start_count == 1,
            expected="Exactly one dma_start() call (not three separate transfers)",
            actual=f"{start_count} dma_start call(s)",
            check_type="constraint",
        )
    )

    # block_count in dma_config should be 3 (literal or a #define resolving to 3)
    block_count = extract_numeric(code, r"\.block_count\s*=\s*(\w+)")
    details.append(
        CheckDetail(
            check_name="block_count_three",
            passed=block_count == 3,
            expected=".block_count = 3 in dma_config",
            actual=f"block_count = {block_count}",
            check_type="constraint",
        )
    )

    # head_block points to first descriptor
    has_head_block = bool(
        re.search(r"\.head_block\s*=\s*(?:&\s*\w+|\w+\s*[,;])", code)
    )
    details.append(
        CheckDetail(
            check_name="head_block_set",
            passed=has_head_block,
            expected=".head_block = &first_block in dma_config",
            actual="present" if has_head_block else "missing",
            check_type="constraint",
        )
    )

    return details


def _close_paren(text: str, open_pos: int) -> int:
    """Index of the ``)`` matching the ``(`` at ``open_pos`` (or len(text))."""
    depth = 0
    for i in range(open_pos, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return i
    return len(text)


def _split_args(text: str) -> list[str]:
    """Top-level comma-separated pieces of ``text``."""
    parts, depth, cur = [], 0, ""
    for ch in text:
        depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(ch, 0)
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    parts.append(cur.strip())
    return parts


def _inside_loop(code: str, pos: int) -> bool:
    """``pos`` lies in the body of a for/while loop (braced or single statement)."""
    for m in re.finditer(r"\b(?:for|while)\s*\(", code[:pos]):
        depth, i = 1, m.end()
        while i < len(code) and depth:
            depth += {"(": 1, ")": -1}.get(code[i], 0)
            i += 1
        rest = code[i:]
        brace = re.match(r"\s*\{", rest)
        if not brace:
            semi = code.find(";", i)
            if i <= pos <= (semi if semi != -1 else len(code)):
                return True
            continue
        open_at, depth = i + brace.end() - 1, 0
        for j in range(open_at, len(code)):
            depth += {"{": 1, "}": -1}.get(code[j], 0)
            if depth == 0:
                if open_at < pos < j:
                    return True
                break
    return False


def _explicit_links(code: str) -> list[str]:
    """Descriptor addresses stored into some ``next_block`` (one per link)."""
    # `&blk_b`, an array element `&blk[1]`, or `blk + 1`
    links = re.findall(
        r"(?:\.|->)\s*next_block\s*=\s*"
        r"(&\s*\w+(?:\s*\[\s*\w+\s*\])?|\w+\s*\+\s*\w+)\s*[,;}]",
        code,
    )
    sig = re.compile(r"\b(\w+)\s*\(([^;{()]*)\)\s*\{")
    for m in re.finditer(r"->\s*next_block\s*=\s*(\w+)\s*;", code):
        value = m.group(1)
        func = None
        for f in sig.finditer(code, 0, m.start()):
            if f.group(1) not in ("if", "while", "for", "switch"):
                func = f
        if func is None:
            continue
        params = [
            (re.findall(r"\w+", p) or [""])[-1] for p in _split_args(func.group(2))
        ]
        if value not in params:
            continue
        index = params.index(value)
        for call in re.finditer(rf"\b{re.escape(func.group(1))}\s*\(", code):
            if call.start() == func.start(1):
                continue
            args = _split_args(code[call.end() : _close_paren(code, call.end() - 1)])
            # `&blk_b`, an array element `&blk[1]`, or `blk + 1` (not NULL)
            if index < len(args) and re.fullmatch(
                r"&\s*\w+(?:\s*\[\s*\w+\s*\])?|\w+\s*\+\s*\w+", args[index]
            ):
                links.append(args[index])
    return links
