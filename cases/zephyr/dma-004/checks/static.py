"""Static analysis checks for DMA scatter-gather multi-block transfer."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import resolve_define
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import strip_comments
from embedeval.check_utils import strip_string_literals


def _split_top_level(text: str) -> list[str]:
    """Split ``text`` on commas outside (), [] and {}."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


def _descriptor_count(code: str) -> int:
    """Number of ``struct dma_block_config`` objects declared (arrays expanded).

    ``struct dma_block_config blk[SEG_COUNT]`` is three descriptors written
    once; counting the type name's occurrences scores it as one. Pointer
    declarators (``struct dma_block_config *p``) are not descriptors. An array
    whose size cannot be resolved counts as 2 (it is still an array).
    """
    text = strip_string_literals(strip_comments(code))
    total = 0
    for match in re.finditer(r"\bstruct\s+dma_block_config\b(?!\s*\*)", text):
        if re.search(r"[(,]\s*(?:const\s+)?$", text[: match.start()]):
            continue  # by-value function parameter, not a definition
        depth, end = 0, match.end()
        while end < len(text):
            ch = text[end]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == ";" and depth == 0:
                break
            end += 1
        for declarator in _split_top_level(text[match.end() : end]):
            decl = re.match(r"\s*(\*)?\s*\w+\s*(?:\[([^\]]*)\])?\s*(=\s*(.*))?$", declarator, re.S)
            if not decl or decl.group(1):
                continue
            dim, init = decl.group(2), decl.group(4)
            if dim is None:
                total += 1
            elif dim.strip().isdigit():
                total += int(dim)
            elif re.fullmatch(r"\s*\w+\s*", dim) and resolve_define(code, dim.strip()) is not None:
                total += resolve_define(code, dim.strip()) or 0
            elif not dim.strip() and init and init.strip().startswith("{"):
                inner = init.strip()[1 : init.strip().rfind("}")]
                total += len([p for p in _split_top_level(inner) if p.strip()])
            else:
                total += 2
    return total


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA scatter-gather code structure and required elements."""
    details: list[CheckDetail] = []

    # Check 1: DMA header included
    has_dma_h = scoped_contains(generated_code, 'zephyr/drivers/dma.h', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dma_header_included",
            passed=has_dma_h,
            expected="zephyr/drivers/dma.h included",
            actual="present" if has_dma_h else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: next_block pointer used
    has_next_block = scoped_contains(generated_code, 'next_block', scope='code_only')
    details.append(
        CheckDetail(
            check_name="next_block_pointer_used",
            passed=has_next_block,
            expected="next_block pointer used to chain block descriptors",
            actual="present" if has_next_block else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: block_count set in dma_config
    has_block_count = scoped_contains(generated_code, 'block_count', scope='code_only')
    details.append(
        CheckDetail(
            check_name="block_count_set",
            passed=has_block_count,
            expected="block_count field set in struct dma_config",
            actual="present" if has_block_count else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: head_block set
    has_head_block = scoped_contains(generated_code, 'head_block', scope='code_only')
    details.append(
        CheckDetail(
            check_name="head_block_set",
            passed=has_head_block,
            expected="head_block pointer set in struct dma_config",
            actual="present" if has_head_block else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: Multiple block descriptors defined (at least 2)
    block_count = _descriptor_count(generated_code)
    has_multiple = block_count >= 2
    details.append(
        CheckDetail(
            check_name="multiple_block_descriptors",
            passed=has_multiple,
            expected="At least 2 dma_block_config descriptors defined",
            actual=f"{block_count} dma_block_config descriptor(s) declared",
            check_type="exact_match",
        )
    )

    return details
