"""Behavioral checks for PSA Crypto random number generation."""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    scoped_contains,
    strip_comments,
)
from embedeval.check_utils import blank_comments
from embedeval.models import CheckDetail
from embedeval.check_utils import ordered_in_call_flow


def _extract_psa_error_blocks(code: str) -> list[str]:
    """Extract PSA-style error blocks: if (status != PSA_SUCCESS) { ... }"""
    blocks = []
    for match in re.finditer(
        r"if\s*\([^)]*(?:PSA_SUCCESS|!=\s*0|<\s*0)[^)]*\)\s*\{",
        code,
    ):
        start = match.end()
        depth = 1
        for i in range(start, len(code)):
            if code[i] == "{":
                depth += 1
            elif code[i] == "}":
                depth -= 1
            if depth == 0:
                blocks.append(code[start:i])
                break
    return blocks



# --- result / verdict analysis (comments and strings blanked, offsets kept) ---


_PRINT_CALL = re.compile(
    r"(?:printk|printf|puts|snprintf|sprintf|fprintf|LOG_\w+|shell_\w+)$"
)


def _code_text(code: str) -> str:
    """Comments and string contents blanked; every offset preserved."""
    text = blank_comments(code)

    def _blank(m: "re.Match[str]") -> str:
        s = m.group(0)
        return s[0] + " " * (len(s) - 2) + s[-1]

    text = re.sub(r'"(?:[^"\\\n]|\\.)*"', _blank, text)
    return re.sub(r"'(?:[^'\\\n]|\\.)*'", _blank, text)


def _stmt_span(text: str, pos: int) -> tuple[int, int]:
    start = max(text.rfind(c, 0, pos) for c in ";{}") + 1
    ends = [i for i in (text.find(";", pos), text.find("{", pos)) if i != -1]
    return start, (min(ends) if ends else len(text))


def _paren_end(text: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _scope_end(text: str, pos: int) -> int:
    depth = 0
    for i in range(pos, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth < 0:
                return i
    return len(text)


def _used_as_check(text: str, pos: int, end: int) -> bool:
    """Is the expression text[pos:end] tested, returned or handed to a checker?"""
    s, e = _stmt_span(text, pos)
    raw = text[s:e]
    off = s + len(raw) - len(raw.lstrip())  # offset of stmt in text
    stmt = raw.strip()
    if re.match(r"(?:else\s+)?(?:if|while|switch|return|for)\b", stmt):
        return True
    before = text[s:pos].rstrip()
    after = text[end:e].lstrip()
    if re.search(r"(?:[!=<>]=|[<>]|&&|\|\||!|\?|:)$", before):
        return True
    if re.match(r"(?:[!=<>]=|<(?!<)|>(?!>)|&&|\|\||\?)", after):
        return True
    call = re.match(r"(?:[\w.\->\[\]]+\s*=\s*)?(\w+)\s*\(", stmt)
    if call and not _PRINT_CALL.match(call.group(1)) and call.group(1) != "void":
        # handed to a helper/macro (CHECK(status), handle_err(...)), or
        # copied into another result variable
        if off + call.start(1) < pos:
            return True
    if re.match(r"[\w.\->]+\s*=(?!=)", stmt) and off + stmt.find("=") < pos:
        return True  # copied into another variable that carries the result
    return False


def api_result_checked(code: str, api: str) -> bool:
    """Every call of ``api`` has its result tested (directly or via the variable
    it is assigned to, before that variable is overwritten)."""
    text = _code_text(code)
    sites = [m for m in re.finditer(rf"\b{re.escape(api)}\s*\(", text)]
    if not sites:
        return True  # absence is graded by other checks
    for m in sites:
        call_end = _paren_end(text, m.end() - 1)
        s, _ = _stmt_span(text, m.start())
        prefix = text[s : m.start()].rstrip()
        assign = re.search(r"([A-Za-z_]\w*(?:(?:\.|->)\w+)*)\s*(?<![=!<>])=$", prefix)
        if assign and not re.match(r"(?:else\s+)?(?:if|while|return)\b", text[s:].strip()):
            var = assign.group(1)
            limit = _scope_end(text, call_end)
            ok = False
            for u in re.finditer(rf"(?<![\w.>]){re.escape(var)}\b", text[call_end:limit]):
                upos = call_end + u.start()
                uend = call_end + u.end()
                if re.match(r"\s*=(?!=)", text[uend:]):
                    break  # overwritten before any check
                if _used_as_check(text, upos, uend):
                    ok = True
                    break
            if not ok:
                return False
        elif not _used_as_check(text, m.start(), call_end):
            return False
    return True


def _branch_span(text: str, cond_end: int) -> tuple[int, int]:
    """Span of the statement/block that follows an if-condition."""
    i = cond_end
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        depth = 0
        for j in range(i, len(text)):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    return i, j
    semi = text.find(";", i)
    return i, (semi if semi != -1 else len(text))


def _verdicts(code: str, start: int, end: int) -> tuple[bool, bool]:
    """(prints success, prints failure) in code[start:end], by its string literals."""
    lits = re.findall(r'"((?:[^"\\\n]|\\.)*)"', code[start:end])
    fail = any(re.search(r"FAIL|MISMATCH|mismatch|[Ff]ailed|ERROR", s) for s in lits)
    ok = any(
        re.search(r"\bOK\b|[Ss]uccess|PASS|\bmatch", s)
        and not re.search(r"FAIL|MISMATCH|mismatch|[Ff]ailed|ERROR", s)
        for s in lits
    )
    return ok, fail


def _enclosing_if(text: str, pos: int) -> tuple[int, int] | None:
    """(start of condition '(' , end after ')') of the if whose condition holds pos."""
    for m in re.finditer(r"\bif\s*\(", text[:pos]):
        open_idx = m.end() - 1
        close = _paren_end(text, open_idx)
        if open_idx < pos < close:
            best = (open_idx, close)
    return locals().get("best")


def rng_verdict_problems(code: str) -> list[str]:
    """The non-zero health check: the counter must count what the verdict
    assumes, and "OK" must not be printed on a condition that is always true
    or that holds for an all-zero buffer."""
    text = _code_text(code)
    counters = {}
    for m in re.finditer(
        r"\bif\s*\(([^()]*\[[^\]]+\][^()]*)\)\s*\{?\s*"
        r"(?:\+\+\s*([A-Za-z_]\w*)|([A-Za-z_]\w*)\s*(?:\+\+|\+=\s*1\b))",
        text,
    ):
        cond = m.group(1)
        var = m.group(2) or m.group(3)
        if re.search(r"!=\s*0|>\s*0", cond) or re.fullmatch(r"\s*[\w.\->]+\s*\[[^\]]+\]\s*", cond):
            counters[var] = "nonzero"
        elif re.search(r"==\s*0|^\s*!", cond):
            counters[var] = "zero"
    for m in re.finditer(r"([A-Za-z_]\w*)\s*\+=\s*\(?\s*([^;]*\[[^\]]+\][^;]*)\)?\s*;", text):
        cond = m.group(2)
        if re.search(r"!=\s*0", cond):
            counters[m.group(1)] = "nonzero"
        elif re.search(r"==\s*0", cond):
            counters[m.group(1)] = "zero"
    problems = []
    for var, kind in counters.items():

        def means(t, mm, kind=kind):
            after = t[mm.end():].lstrip()
            before = t[: mm.start()].rstrip()
            if re.match(r"(?:>=\s*0\b|>\s*-\s*1\b)", after):
                return "always"
            if re.match(r"(?:>\s*0|!=\s*0|>=\s*1)\b", after) or re.search(r"\b0\s*(?:<|!=)$", before):
                pos = True
            elif re.match(r"(?:==\s*0|<\s*1|<=\s*0)\b", after) or re.search(r"\b0\s*==$", before):
                pos = False
            elif re.match(r"(?:\)|&&|\|\|)", after) and re.search(r"(?:\(|&&|\|\||!)$", before):
                pos = not (before.endswith("!") and not before.endswith("!="))
            else:
                return None  # compared to the buffer size etc.: not judged
            # pos: "counter > 0". Good outcome when counting non-zero bytes.
            return pos if kind == "nonzero" else (False if pos else True)

        problems += _inverted_with_always(code, text, rf"\b{re.escape(var)}\b", means)
    return problems


def _inverted_with_always(code, text, term_re, means):
    out = []
    for m in re.finditer(term_re, text):
        span = _enclosing_if(text, m.start())
        if not span:
            continue
        good = means(text, m)
        if good is None:
            continue
        b0, b1 = _branch_span(text, span[1])
        ok, fail = _verdicts(code, b0, b1)
        if good == "always" and ok:
            out.append(code[span[0] : span[1]].strip())
        elif good is True and fail and not ok:
            out.append(code[span[0] : span[1]].strip())
        elif good is False and ok and not fail:
            out.append(code[span[0] : span[1]].strip())
    return out


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate RNG behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: init before psa_generate_random, following calls into helpers (the
    # PSA work lives in the interface functions; init may be in main or in
    # each function)
    init_first = ordered_in_call_flow(
        generated_code, ["psa_crypto_init"], ['psa_generate_random']
    )
    details.append(
        CheckDetail(
            check_name="init_before_generate",
            passed=init_first,
            expected="psa_crypto_init() before psa_generate_random()",
            actual="correct order" if init_first else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check 2: Buffer initialized to zero before use (proves RNG actually wrote data)
    has_memset_zero = (
        scoped_contains(generated_code, 'memset', scope='code_only') and scoped_contains(generated_code, '0', scope='code_only')
        or scoped_contains(generated_code, '{0}', scope='code_only')
        or scoped_contains(generated_code, '= {0}', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="buffer_zeroed_before_rng",
            passed=has_memset_zero,
            expected="Buffer initialized to zero before psa_generate_random",
            actual="zeroed" if has_memset_zero else "not zeroed (cannot verify RNG output)",
            check_type="constraint",
        )
    )

    # Check 3: Non-zero check performed on result
    has_nonzero_check = bool(
        re.search(r"!=\s*0\b|>\s*0\b", generated_code)
        or "nonzero" in generated_code.lower()
        or "non_zero" in generated_code.lower()
        or "non-zero" in generated_code.lower()
    )
    details.append(
        CheckDetail(
            check_name="nonzero_verification",
            passed=has_nonzero_check,
            expected="At least one non-zero byte check on RNG output",
            actual="check found" if has_nonzero_check else "no verification of RNG output",
            check_type="constraint",
        )
    )

    # Check 4: Result printed
    has_print = scoped_contains(generated_code, 'printk', scope='code_only') or scoped_contains(generated_code, 'printf', scope='code_only')
    details.append(
        CheckDetail(
            check_name="result_printed",
            passed=has_print,
            expected="Result printed (RNG OK / RNG FAILED)",
            actual="present" if has_print else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Buffer size is at least 16 bytes (meaningful RNG test)
    sizes = [int(x) for x in re.findall(r"\b(\d+)\b", generated_code)]
    has_adequate_size = any(s >= 16 for s in sizes) or scoped_contains(generated_code, 'RNG_BUF_SIZE', scope='code_only')
    details.append(
        CheckDetail(
            check_name="buffer_size_adequate",
            passed=has_adequate_size,
            expected="RNG buffer >= 16 bytes",
            actual="adequate" if has_adequate_size else "buffer may be too small",
            check_type="constraint",
        )
    )

    # Check 6: No rand()/srand() used (insecure PRNG, not cryptographic)
    # LLM failure: using C stdlib rand() instead of PSA CSPRNG
    has_rand = bool(re.search(r"\brand\s*\(|\bsrand\s*\(", stripped))
    details.append(
        CheckDetail(
            check_name="no_insecure_rand",
            passed=not has_rand,
            expected="No rand()/srand() — use psa_generate_random() for security",
            actual="clean" if not has_rand else "rand()/srand() found — insecure PRNG",
            check_type="constraint",
        )
    )

    # Check 7: PSA return value stored and checked (not silently discarded)
    # LLM failure: calling psa_generate_random without checking return value
    has_return_check = bool(re.search(r"(status|ret|rc)\s*=\s*psa_generate_random", generated_code))
    details.append(
        CheckDetail(
            check_name="rng_return_value_checked",
            passed=has_return_check,
            expected="psa_generate_random() return value stored and checked",
            actual="present" if has_return_check else "return value may be discarded",
            check_type="constraint",
        )
    )

    # Check 8: Error path handled (failure message printed when RNG fails)
    # LLM failure: ignoring psa_generate_random failure, using uninitialized buffer
    error_blocks = _extract_psa_error_blocks(generated_code)
    has_error_print = any(
        "printk" in block or "printf" in block
        for block in error_blocks
    )
    details.append(
        CheckDetail(
            check_name="error_path_handled",
            passed=has_error_print,
            expected="Error path prints failure message when psa_generate_random fails",
            actual="present" if has_error_print else "missing (silent failure on error)",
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

    # Check 10: psa_crypto_init() result tested (prompt req 2)
    init_checked = api_result_checked(generated_code, "psa_crypto_init")
    details.append(
        CheckDetail(
            check_name="psa_init_result_checked",
            passed=init_checked,
            expected="psa_crypto_init() result tested (against PSA_SUCCESS)",
            actual="checked" if init_checked else "result ignored",
            check_type="constraint",
        )
    )

    # Check 11: the all-zero health check decides the verdict (prompt reqs 7, 9):
    # "RNG OK" not on an always-true condition, nor when only zero bytes counted.
    bad_verdict = rng_verdict_problems(generated_code)
    details.append(
        CheckDetail(
            check_name="rng_verdict_follows_nonzero_count",
            passed=not bad_verdict,
            expected="RNG OK only when the non-zero byte count is above zero",
            actual="consistent" if not bad_verdict else f"wrong verdict: if {bad_verdict[0]}",
            check_type="constraint",
        )
    )

    # In main(), fill_random() gets the whole buffer: the length folds (via
    # sizeof, #defines and const ints) to the declared size of the array it
    # is given. Unfoldable lengths/buffers pass.
    short = []
    for _name, args, at in _call_sites(generated_code, ("fill_random",)):
        if len(args) != 2:
            continue
        buf = _arg_buffer(args[0])
        n = _fold_len(generated_code, args[1], at)
        size = _array_size(generated_code, buf, at) if buf else None
        if n is not None and ((size is not None and n != size) or (size is None and buf and n < 32)):
            short.append(f"fill_random({buf}, {n}) on a {size if size is not None else '?'}-byte buffer")
    details.append(
        CheckDetail(
            check_name="main_fills_whole_buffer",
            passed=not short,
            expected="fill_random() asked for every byte of the 32-byte buffer",
            actual="ok" if not short else "; ".join(short[:2]),
            check_type="constraint",
        )
    )

    return details


# --- minimal C expression evaluator ------------------------------------------
# Static analysis only: the submission is tokenised and its integer
# expressions are folded in Python. Nothing is compiled or executed. Anything
# the evaluator does not model raises _Unknown, and callers then pass the
# check (an open hole is better than failing correct code).


class _Unknown(Exception):
    """The expression uses something the evaluator does not model."""


_C_TOKEN = re.compile(
    r"\s*(?:(?P<str>\"(?:[^\"\\\n]|\\.)*\")|(?P<chr>'(?:[^'\\\n]|\\.)+')"
    r"|(?P<num>0[xX][0-9a-fA-F]+|\d+)[uUlL]*"
    r"|(?P<id>[A-Za-z_]\w*)"
    r"|(?P<op>->|<<=|>>=|<<|>>|<=|>=|==|!=|&&|\|\||\+\+|--|[-+*/%&|^]=|[-+*/%<>!~&|^?:().,;\[\]{}=]))"
)
_C_BIN = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6, "<": 7, ">": 7,
          "<=": 7, ">=": 7, "<<": 8, ">>": 8, "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}
_C_TYPE_WORDS = {"const", "volatile", "unsigned", "signed", "struct", "enum", "union", "int",
                 "char", "short", "long", "bool", "_Bool", "void", "static", "register"}
_C_ESC = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, "'": 39, '"': 34}


def _c_tokens(code: str) -> list[tuple[str, str, int]]:
    """(kind, text, offset) tokens of ``code``; comments and preprocessor lines dropped."""
    text = blank_comments(code)
    text = re.sub(r"^[ \t]*#(?:[^\n]*\\\n)*[^\n]*", lambda m: " " * len(m.group(0)), text, flags=re.MULTILINE)
    out, pos = [], 0
    while pos < len(text):
        m = _C_TOKEN.match(text, pos)
        if not m or m.end() == pos:
            if text[pos:].strip() == "":
                break
            pos += 1  # stray character: skip it
            continue
        pos = m.end()
        kind = m.lastgroup
        out.append((kind, m.group(kind), m.start(kind)))
    return out


def _c_defines(code: str) -> dict[str, str]:
    """Object-like ``#define NAME value`` bodies (comments removed)."""
    out = {}
    for m in re.finditer(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(?!\()[ \t]*([^\n]*)", blank_comments(code), re.MULTILINE):
        out.setdefault(m.group(1), m.group(2).strip())
    return out


def _c_is_type_word(tok: str) -> bool:
    return tok in _C_TYPE_WORDS or bool(re.fullmatch(r"\w+_t", tok))


class _CEval:
    """Pratt parser over a token list that evaluates as it parses.

    ``live=False`` parses without evaluating (the untaken side of ``&&``,
    ``||`` and ``?:``). Subclasses resolve names, members and calls.
    """

    def __init__(self, toks: list[tuple[str, str]]):
        self.t = toks

    def tok(self, i: int) -> str | None:
        return self.t[i][1] if i < len(self.t) else None

    def kind(self, i: int) -> str | None:
        return self.t[i][0] if i < len(self.t) else None

    def close_of(self, i: int) -> int:
        """Index of the bracket closing the one at ``i``."""
        pairs = {"(": ")", "[": "]", "{": "}"}
        op, cl, depth = self.tok(i), pairs[self.tok(i)], 0
        for j in range(i, len(self.t)):
            if self.kind(j) == "op":
                if self.t[j][1] == op:
                    depth += 1
                elif self.t[j][1] == cl:
                    depth -= 1
                    if depth == 0:
                        return j
        raise _Unknown("unbalanced")

    # -- hooks -----------------------------------------------------------
    def ident(self, name: str):
        raise _Unknown(name)

    def path(self, root: str, fields: list[str]):
        raise _Unknown(root + "".join(fields))

    def call(self, name: str, args: list[tuple[int, int]]):
        raise _Unknown(name + "()")

    def sizeof(self, lo: int, hi: int):
        raise _Unknown("sizeof")

    # -- grammar ---------------------------------------------------------
    @staticmethod
    def truth(v) -> bool:
        if isinstance(v, bool) or isinstance(v, int):
            return bool(v)
        raise _Unknown("truth of non-integer")

    @staticmethod
    def num(v) -> int:
        if isinstance(v, bool) or isinstance(v, int):
            return int(v)
        raise _Unknown("non-integer operand")

    def expr(self, i: int, live: bool = True):
        v, i = self.binary(i, 1, live)
        if self.tok(i) == "?" and self.kind(i) == "op":
            c = self.truth(v) if live else None
            a, i = self.expr(i + 1, live and c is True)
            if self.tok(i) != ":":
                raise _Unknown("?:")
            b, i = self.expr(i + 1, live and c is False)
            v = (a if c else b) if live else None
        return v, i

    def binary(self, i: int, minp: int, live: bool):
        v, i = self.unary(i, live)
        while True:
            op = self.tok(i)
            p = _C_BIN.get(op) if self.kind(i) == "op" else None
            if p is None or p < minp:
                return v, i
            if op in ("&&", "||"):
                lv = self.truth(v) if live else None
                rlive = live and (lv if op == "&&" else not lv)
                r, i = self.binary(i + 1, p + 1, bool(rlive))
                if live:
                    v = int(self.truth(r)) if rlive else int(op == "||")
                continue
            r, i = self.binary(i + 1, p + 1, live)
            if live:
                if op in ("==", "!=") and not isinstance(v, int) and not isinstance(r, int):
                    raise _Unknown("non-integer compare")
                a, b = self.num(v), self.num(r)
                if op in ("/", "%") and b == 0:
                    raise _Unknown("division by zero")
                v = {
                    "|": lambda: a | b, "^": lambda: a ^ b, "&": lambda: a & b,
                    "==": lambda: int(a == b), "!=": lambda: int(a != b),
                    "<": lambda: int(a < b), ">": lambda: int(a > b),
                    "<=": lambda: int(a <= b), ">=": lambda: int(a >= b),
                    "<<": lambda: a << b, ">>": lambda: a >> b, "+": lambda: a + b,
                    "-": lambda: a - b, "*": lambda: a * b,
                    "/": lambda: int(a / b), "%": lambda: a - int(a / b) * b,
                }[op]()

    def _is_cast(self, i: int) -> int | None:
        """Index after ``)`` when ``(`` at ``i`` opens a cast."""
        j, saw_type = i + 1, False
        while self.tok(j) not in (None, ")"):
            t = self.tok(j)
            if self.kind(j) == "id" and (_c_is_type_word(t) or (saw_type and self.tok(j - 1) in ("struct", "enum", "union"))):
                saw_type = True
            elif t != "*":
                return None
            j += 1
        return j + 1 if saw_type and self.tok(j) == ")" else None

    def unary(self, i: int, live: bool):
        t, k = self.tok(i), self.kind(i)
        if k == "op" and t in ("!", "-", "~", "+"):
            v, i = self.unary(i + 1, live)
            if live:
                v = {"!": lambda: int(not self.truth(v)), "-": lambda: -self.num(v),
                     "~": lambda: ~self.num(v), "+": lambda: self.num(v)}[t]()
            return v, i
        if k == "op" and t in ("&", "*"):
            return self.unary(i + 1, live)  # address-of / dereference: same object
        if k == "op" and t in ("++", "--"):
            raise _Unknown("pre-increment")
        if k == "op" and t == "(":
            after = self._is_cast(i)
            if after is not None:
                return self.unary(after, live)
        if k == "id" and t == "sizeof":
            if self.tok(i + 1) == "(":
                close = self.close_of(i + 1)
                return (self.sizeof(i + 2, close) if live else None), close + 1
            v, j = self.postfix(i + 1, False)
            return (self.sizeof(i + 1, j) if live else None), j
        return self.postfix(i, live)

    def postfix(self, i: int, live: bool):
        t, k = self.tok(i), self.kind(i)
        if k == "num":
            v, i = int(t, 0), i + 1
        elif k == "chr":
            body = t[1:-1]
            if body.startswith("\\"):
                if body[1:] not in _C_ESC:
                    raise _Unknown("char escape")
                v = _C_ESC[body[1:]]
            else:
                v = ord(body[0])
            i += 1
        elif k == "str":
            v, i = ("str", t), i + 1
            while self.kind(i) == "str":
                i += 1
        elif k == "op" and t == "(":
            close = self.close_of(i)
            v, j = self.expr(i + 1, live)
            if j != close:
                raise _Unknown("comma expression")
            i = close + 1
            if self.tok(i) in (".", "->", "["):
                raise _Unknown("member of parenthesised expression")
        elif k == "id":
            if t in ("true", "false"):
                return int(t == "true"), i + 1
            name, i = t, i + 1
            if self.tok(i) == "(":
                close = self.close_of(i)
                args, start, depth = [], i + 1, 0
                for j in range(i + 1, close):
                    if self.kind(j) != "op":
                        continue
                    if self.t[j][1] in "([{":
                        depth += 1
                    elif self.t[j][1] in ")]}":
                        depth -= 1
                    elif self.t[j][1] == "," and depth == 0:
                        args.append((start, j))
                        start = j + 1
                if start < close:
                    args.append((start, close))
                v = self.call(name, args) if live else None
                i = close + 1
                if self.tok(i) in (".", "->", "["):
                    raise _Unknown("member of call result")
                return v, i
            fields = []
            while self.tok(i) in (".", "->", "["):
                if self.tok(i) == "[":
                    close = self.close_of(i)
                    idx, _ = self.expr(i + 1, live)
                    fields.append(("[]", idx))
                    i = close + 1
                elif self.kind(i + 1) == "id":
                    fields.append((self.tok(i), self.tok(i + 1)))
                    i += 2
                else:
                    raise _Unknown("member syntax")
            if not live:
                return None, i
            v = self.path(name, fields) if fields else self.ident(name)
        else:
            raise _Unknown(f"token {t!r}")
        if self.tok(i) in ("++", "--"):
            raise _Unknown("post-increment")
        return v, i


# --- byte counts passed to the RNG / KDF, folded from #defines and sizeof ----
_BYTE_TYPES = {"uint8_t": 1, "int8_t": 1, "char": 1, "u8_t": 1, "uint16_t": 2, "int16_t": 2,
               "uint32_t": 4, "int32_t": 4, "uint64_t": 8, "int64_t": 8}


class _LenEval(_CEval):
    """Folds a length argument: literals, #defines, const ints, sizeof(array)."""

    def __init__(self, toks, code, at, depth=0):
        super().__init__(toks)
        self.code, self.at, self.depth = code, at, depth
        self.defines = _c_defines(code)

    def _sub(self, text):
        if self.depth > 6:
            raise _Unknown("define depth")
        sub = _LenEval(_c_tokens(text), self.code, self.at, self.depth + 1)
        if not sub.t:
            raise _Unknown("empty")
        v, j = sub.expr(0)
        if j != len(sub.t):
            raise _Unknown(text)
        return v

    def ident(self, name):
        if name in self.defines:
            return self._sub(self.defines[name])
        m = re.search(rf"\bconst\s+[\w\s]*?\b{re.escape(name)}\s*=\s*([^;,]+)[;,]", blank_comments(self.code))
        if m:
            return self._sub(m.group(1))
        raise _Unknown(name)

    def array_bytes(self, name):
        """Byte size of array ``name`` (the declaration nearest before the call)."""
        text = blank_comments(self.code)
        decls = [
            m for m in re.finditer(
                rf"\b(u?int(?:8|16|32|64)_t|u8_t|(?:unsigned\s+|signed\s+)?char)\s+{re.escape(name)}\s*\[([^\]]*)\]", text
            )
        ]
        before = [m for m in decls if m.start() < self.at] or decls
        if not before:
            raise _Unknown(name)
        m = before[-1]
        elem = 1 if "char" in m.group(1) else _BYTE_TYPES[m.group(1)]
        if not m.group(2).strip():
            raise _Unknown("unsized array")
        return elem * self.num(self._sub(m.group(2)))

    def sizeof(self, lo, hi):
        if hi - lo == 1 and self.kind(lo) == "id":
            if self.tok(lo) in _BYTE_TYPES:
                return _BYTE_TYPES[self.tok(lo)]
            return self.array_bytes(self.tok(lo))
        raise _Unknown("sizeof expression")

    def call(self, name, args):
        if name == "ARRAY_SIZE" and len(args) == 1 and args[0][1] - args[0][0] == 1:
            return self.array_bytes(self.tok(args[0][0]))  # byte arrays only
        raise _Unknown(name)


def _call_sites(code: str, names: tuple[str, ...]):
    """(name, buffer name or None, folded length or None, offset) per call of ``names``."""
    toks = _c_tokens(code)
    ev = _CEval(toks)
    out = []
    for i, (kind, tok, _pos) in enumerate(toks):
        if kind != "id" or tok not in names or ev.tok(i + 1) != "(":
            continue
        if i > 0 and toks[i - 1][0] == "id" and toks[i - 1][1] != "return":
            continue  # declaration or definition
        close = ev.close_of(i + 1)
        args, start, depth = [], i + 2, 0
        for j in range(i + 2, close):
            if toks[j][0] != "op":
                continue
            if toks[j][1] in "([{":
                depth += 1
            elif toks[j][1] in ")]}":
                depth -= 1
            elif toks[j][1] == "," and depth == 0:
                args.append((start, j))
                start = j + 1
        args.append((start, close))
        out.append((tok, [(toks, lo, hi) for lo, hi in args], toks[i][2]))
    return out


def _arg_buffer(arg) -> str | None:
    """Name of the array an argument points at: ``buf``, ``&buf[0]``, ``(uint8_t *)buf``."""
    toks, lo, hi = arg
    words = [t[1] for t in toks[lo:hi]]
    while words and words[0] == "(":
        close = words.index(")") if ")" in words else -1
        if close <= 0 or not all(re.fullmatch(r"\w+|\*", w) for w in words[1:close]):
            break
        words = words[close + 1 :]
    if len(words) == 1 and re.fullmatch(r"[A-Za-z_]\w*", words[0]):
        return words[0]
    if len(words) == 5 and words[0] == "&" and words[2] == "[" and words[3] == "0" and words[4] == "]":
        return words[1]
    return None


def _fold_len(code: str, arg, at: int) -> int | None:
    toks, lo, hi = arg
    try:
        ev = _LenEval(toks, code, at)
        v, j = ev.expr(lo)
        return ev.num(v) if j == hi else None
    except (_Unknown, RecursionError):
        return None


def _array_size(code: str, name: str, at: int) -> int | None:
    try:
        return _LenEval([], code, at).array_bytes(name)
    except (_Unknown, KeyError, RecursionError):
        return None
