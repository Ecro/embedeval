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
    # (blocks[i].next_block = &blocks[i + 1] / blocks + i + 1).
    explicit_links = re.findall(
        r"\.next_block\s*=\s*&\s*\w+\s*[,;]", code
    )
    indexed_link = re.search(
        r"\.next_block\s*=[^;]*?(?:&\s*\w+\s*\[|\b\w+\s*\+\s*\w)", code
    )
    in_loop = bool(indexed_link) and bool(
        re.search(r"\b(?:for|while)\s*\(", code[: indexed_link.start()])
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
