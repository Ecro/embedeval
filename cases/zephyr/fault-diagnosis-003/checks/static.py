"""Static checks for fault-diagnosis-003 (crash record in no-init RAM).

The hidden Ztest suite grades the record's behaviour. What it cannot observe
on native_sim is *where* ``crash_rec`` lives: the host loader zeroes every
section there, and no-init input sections land among .bss, so a record in
plain .bss behaves the same. The prompt requires the record to be placed so
that boot code neither initialises nor zeroes it, which on Zephyr means the
no-init section (``__noinit`` or an explicit ``.noinit`` section attribute),
with no initialiser.
"""

import re

from embedeval.check_utils import strip_comments
from embedeval.models import CheckDetail

_DEFINE_RE = re.compile(
    r"^[ \t]*#[ \t]*define[ \t]+(\w+)(?!\()[ \t]*(.*)$", re.MULTILINE
)
_NOINIT_RE = re.compile(
    r"\b__noinit\b"
    r"|\b__noinit_named\s*\("
    r'|\bsection\s*\(\s*"\.noinit'
    r"|\bZ_GENERIC_SECTION\s*\(\s*\.?noinit\b"
    r"|\b__in_section_unique(?:_named)?\s*\(\s*(?:_NOINIT_SECTION_NAME|noinit)\b"
)


def _object_defines(code: str) -> dict[str, str]:
    return {m.group(1): m.group(2).strip() for m in _DEFINE_RE.finditer(code)}


def _expand(text: str, defines: dict[str, str]) -> str:
    for _ in range(5):
        new = re.sub(
            r"\b\w+\b", lambda m: defines.get(m.group(0), m.group(0)), text
        )
        if new == text:
            break
        text = new
    return text


def _top_level_statements(code: str) -> list[str]:
    """Statements at file scope, with brace bodies collapsed to ``{}``."""
    code = re.sub(r"\\\n", " ", code)
    code = re.sub(r"^[ \t]*#.*$", "", code, flags=re.MULTILINE)
    out = []
    depth = 0
    for ch in code:
        if ch == "{":
            if depth == 0:
                out.append("{")
            depth += 1
        elif ch == "}":
            depth = max(depth - 1, 0)
            if depth == 0:
                out.append("}")
        elif depth == 0:
            out.append(ch)
    return "".join(out).split(";")


def _name_at_paren_depth0(stmt: str, name: str) -> int:
    depth = 0
    for m in re.finditer(r"[()]|\b" + re.escape(name) + r"\b", stmt):
        tok = m.group(0)
        if tok == "(":
            depth += 1
        elif tok == ")":
            depth -= 1
        elif depth == 0:
            return m.start()
    return -1


def crash_rec_definitions(code: str) -> list[str]:
    """File-scope definitions of ``crash_rec`` (not extern), macros expanded."""
    clean = strip_comments(code)
    defines = _object_defines(clean)
    found = []
    for stmt in _top_level_statements(clean):
        stmt = _expand(stmt, defines)
        if "crash_record" not in stmt or re.search(r"\bextern\b", stmt):
            continue
        if _name_at_paren_depth0(stmt, "crash_rec") < 0:
            continue
        found.append(" ".join(stmt.split()))
    return found


def run_checks(generated_code: str) -> list[CheckDetail]:
    defs = crash_rec_definitions(generated_code)
    problems = []
    if not defs:
        problems.append("no file-scope definition of crash_rec found")
    for d in defs:
        if not _NOINIT_RE.search(d):
            problems.append(f"not in the no-init section: {d[-120:]}")
        tail = d[_name_at_paren_depth0(d, "crash_rec") :]
        if "=" in tail:
            problems.append(f"has an initialiser: {d[-120:]}")
    return [
        CheckDetail(
            check_name="crash_rec_in_noinit_ram",
            passed=not problems,
            expected="crash_rec in the no-init section (__noinit), no initialiser",
            actual="; ".join(problems) if problems else "crash_rec is __noinit",
            check_type="constraint",
        )
    ]
