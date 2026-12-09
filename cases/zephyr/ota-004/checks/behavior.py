"""Behavioral checks for image version check before OTA update."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate image version comparison behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Reads bank header before comparing versions
    # (LLM failure: hardcoding version, not reading from flash)
    header_pos = find_in_code(generated_code, "boot_read_bank_header")
    details.append(
        CheckDetail(
            check_name="reads_bank_header",
            passed=header_pos != -1,
            expected="boot_read_bank_header() called to get running version",
            actual="present" if header_pos != -1 else "missing (hardcoded version?)",
            check_type="constraint",
        )
    )

    # Check 2: Version comparison performed (not unconditionally accepting)
    # (LLM failure: always proceeding without comparing versions)
    has_comparison = any(
        op in generated_code
        for op in ["major", "minor", "revision"]
    ) and (
        scoped_contains(generated_code, '>', scope='code_only') or scoped_contains(generated_code, '<', scope='code_only') or scoped_contains(generated_code, '!=', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="version_comparison",
            passed=has_comparison,
            expected="Version fields compared (major, minor, revision)",
            actual="present" if has_comparison else "missing (always accepting update?)",
            check_type="constraint",
        )
    )

    # Check 3: Rejection path exists (not always proceeding with OTA)
    has_rejection = "reject" in generated_code.lower() or (
        "not newer" in generated_code.lower()
    ) or (
        scoped_contains(generated_code, 'return 0', scope='code_only') and "version" in generated_code.lower()
    )
    details.append(
        CheckDetail(
            check_name="rejection_path",
            passed=has_rejection,
            expected="Explicit rejection path when offered version is not newer",
            actual="present" if has_rejection else "missing (always accepting)",
            check_type="constraint",
        )
    )

    # Check 4: Error check on boot_read_bank_header return value
    has_header_err = scoped_contains(generated_code, 'boot_read_bank_header', scope='code_only') and (
        scoped_contains(generated_code, '< 0', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="header_read_error_handling",
            passed=has_header_err,
            expected="Return value of boot_read_bank_header() checked",
            actual="present" if has_header_err else "missing",
            check_type="constraint",
        )
    )

    # Check 5: Running version printed at startup
    has_running_print = (
        scoped_contains(generated_code, 'Running version', scope='code_only') or "running version" in generated_code.lower()
    )
    details.append(
        CheckDetail(
            check_name="running_version_printed",
            passed=has_running_print,
            expected="Running version printed at startup",
            actual="present" if has_running_print else "missing",
            check_type="constraint",
        )
    )

    # Check 6: Version comparison function checks all three fields (major, minor, revision)
    # (LLM failure: only comparing major version — misses minor/patch differences)
    checks_all_fields = (
        scoped_contains(generated_code, 'major', scope='code_only')
        and scoped_contains(generated_code, 'minor', scope='code_only')
        and scoped_contains(generated_code, 'revision', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="all_version_fields_compared",
            passed=checks_all_fields,
            expected="Version comparison covers major, minor, AND revision fields",
            actual="all fields checked" if checks_all_fields else "missing: not all version fields compared (incomplete version check)",
            check_type="constraint",
        )
    )

    # Check 7: boot_read_bank_header return value checked before accessing struct fields
    # (LLM failure: accessing header struct fields even when read fails)
    header_err_pos = -1
    if scoped_contains(generated_code, 'boot_read_bank_header', scope='code_only'):
        header_call_pos = find_in_code(generated_code, "boot_read_bank_header")
        # Look for error check near the header call (within 300 chars)
        nearby = generated_code[header_call_pos:header_call_pos + 300]
        if "< 0" in nearby or "!= 0" in nearby or "ret" in nearby:
            header_err_pos = header_call_pos
    header_checked_before_use = header_err_pos != -1
    details.append(
        CheckDetail(
            check_name="header_return_checked_before_struct_access",
            passed=header_checked_before_use,
            expected="boot_read_bank_header() return value checked before accessing header struct",
            actual="present" if header_checked_before_use else "missing (accessing struct on failed read!)",
            check_type="constraint",
        )
    )

    # Check 8: the accept/reject decision is a strict major->minor->revision
    # comparison and the reject path does not go on to the update. Judged by
    # folding main() (and the helpers it calls) over a grid of offered/running
    # versions; passes when the decision cannot be analysed statically.
    gate = version_gate_problems(generated_code)
    details.append(
        CheckDetail(
            check_name="version_gate_strictly_newer",
            passed=not gate,
            expected="Proceeds only when offered > running (major, then minor, then revision); rejects and returns otherwise",
            actual="not analysed" if gate is None else ("correct" if not gate else "; ".join(gate[:3])),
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


# --- version gate, judged by folding main() over test versions ----------------
_VERSION_FIELDS = ("major", "minor", "revision", "build_num")


class _VerRef:
    """The offered ('O') or running ('R') mcuboot_img_sem_ver."""

    def __init__(self, who: str):
        self.who = who


class _HeaderRef:
    """The struct mcuboot_img_header filled by boot_read_bank_header()."""


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Stop(Exception):
    """A loop/goto/switch: stop following main() (events so far stand)."""


_UNK = object()  # a variable whose value the analysis does not know
_ERR_CALLS = {"memcmp", "strcmp", "strncmp"}


class _GateRun(_CEval):
    """Follow main() for one (offered, running) pair, recording the strings it prints.

    Only control flow and integer arithmetic are modelled; calls to functions
    the submission defines are followed, every other call returns 0 (success)
    without its arguments being evaluated.
    """

    def __init__(self, toks, prog, offered, running):
        super().__init__(toks)
        self.prog = prog
        self.funcs, self.globals, self.defines, self.macros = prog
        self.ver = {"O": offered, "R": running}
        self.frames: list[dict] = [{}]
        self.events: list[str] = []
        self.read_offered = False
        self.steps = 0

    # -- values ----------------------------------------------------------
    @staticmethod
    def truth(v) -> bool:
        if isinstance(v, (_VerRef, _HeaderRef)):
            return True  # a non-NULL pointer
        return _CEval.truth(v)

    @staticmethod
    def num(v) -> int:
        if isinstance(v, (_VerRef, _HeaderRef)):
            return 1  # compared with NULL only
        return _CEval.num(v)

    def ident(self, name):
        frame = self.frames[-1]
        if name in frame:
            if frame[name] is _UNK:
                raise _Unknown(name)
            return frame[name]
        if name == "offered":
            return _VerRef("O")
        if name == "NULL":
            return 0
        if name in self.globals:
            lo, hi = self.globals[name]
            v, j = self.expr(lo)
            if j != hi:
                raise _Unknown(name)
            return v
        if name in self.defines:
            sub = _GateRun(_c_tokens(self.defines[name]), ({}, {}, self.defines, self.macros), *self.ver.values())
            if not sub.t:
                raise _Unknown(name)
            v, j = sub.expr(0)
            if j != len(sub.t):
                raise _Unknown(name)
            return v
        raise _Unknown(name)

    def path(self, root, fields):
        base = self.ident(root)
        names = [f for _op, f in fields]
        if any(op == "[]" for op, _f in fields):
            raise _Unknown("indexed")
        if isinstance(base, _HeaderRef):
            if "sem_ver" in names:
                base, names = _VerRef("R"), names[names.index("sem_ver") + 1 :]
            elif names == ["mcuboot_version"]:
                return 1
            else:
                raise _Unknown("header field")
        if isinstance(base, _VerRef):
            if not names:
                return base
            if len(names) == 1 and names[0] in _VERSION_FIELDS:
                if base.who == "O":
                    self.read_offered = True
                major, minor, rev = self.ver[base.who]
                return {"major": major, "minor": minor, "revision": rev, "build_num": 0}[names[0]]
        raise _Unknown("member")

    def call(self, name, args):
        if name in self.funcs:
            params, body = self.funcs[name]
            values = []
            for lo, hi in args:
                try:
                    v, j = self.expr(lo)
                    values.append(v if j == hi else _UNK)
                except _Unknown:
                    values.append(_UNK)
            if len(self.frames) > 8:
                raise _Unknown("recursion")
            self.frames.append(dict(zip(params, values)))
            try:
                self.block(body)
                return 0
            except _Return as r:
                if r.value is None or r.value is _UNK:
                    return 0
                return r.value
            finally:
                self.frames.pop()
        if name in _ERR_CALLS:
            raise _Unknown(name)
        if name in ("MIN", "MAX", "min", "max") and len(args) == 2:
            a, _ = self.expr(args[0][0])
            b, _ = self.expr(args[1][0])
            return (min if name.lower() == "min" else max)(self.num(a), self.num(b))
        for lo, hi in args:
            for j in range(lo, hi):
                if self.kind(j) == "str":
                    self.events.append(self.tok(j))
        if name in self.macros or (name.isupper() and not name.startswith("LOG_")):
            raise _Unknown(name)  # a function-like macro: its value is not modelled
        return 1 if "ready" in name or "_is_" in name else 0

    # -- statements ------------------------------------------------------
    def skip(self, i: int) -> int:
        t = self.tok(i)
        if t == "{":
            return self.close_of(i) + 1
        if t == "if":
            end = self.skip(self.close_of(i + 1) + 1)
            return self.skip(end + 1) if self.tok(end) == "else" else end
        if t in ("for", "while", "switch"):
            return self.skip(self.close_of(i + 1) + 1)
        if t == "do":
            end = self.skip(i + 1)
            return self.close_of(end + 1) + 2
        depth = 0
        for j in range(i, len(self.t)):
            if self.kind(j) != "op":
                continue
            if self.t[j][1] in ("(", "[", "{"):
                depth += 1
            elif self.t[j][1] in (")", "]", "}"):
                depth -= 1
            elif self.t[j][1] == ";" and depth == 0:
                return j + 1
        raise _Unknown("statement end")

    def block(self, i: int) -> int:
        close = self.close_of(i)
        j = i + 1
        while j < close:
            j = self.stmt(j)
        return close + 1

    def stmt(self, i: int) -> int:
        self.steps += 1
        if self.steps > 4000:
            raise _Unknown("too long")
        t, k = self.tok(i), self.kind(i)
        if t == "{":
            return self.block(i)
        if t == ";":
            return i + 1
        if k == "id" and t == "if":
            close = self.close_of(i + 1)
            c, j = self.expr(i + 2)
            if j != close:
                raise _Unknown("if condition")
            taken = self.truth(c)
            end = self.stmt(close + 1) if taken else self.skip(close + 1)
            if self.tok(end) == "else":
                end = self.skip(end + 1) if taken else self.stmt(end + 1)
            return end
        if k == "id" and t == "return":
            if self.tok(i + 1) == ";":
                raise _Return(None)
            try:
                v, j = self.expr(i + 1)
            except _Unknown:
                raise _Return(_UNK)
            raise _Return(v)
        if k == "id" and t in ("for", "while", "do", "switch", "goto", "break", "continue", "case", "default"):
            raise _Stop()
        if k == "id" and self.kind(i + 1) == "id" or (k == "id" and self.tok(i + 1) == "*" and self.kind(i + 2) == "id" and self.tok(i + 3) in ("=", ";", ",")):
            return self.declaration(i)
        # expression statement or assignment
        end = self.skip(i)
        eq = None
        depth = 0
        for j in range(i, end - 1):
            if self.kind(j) != "op":
                continue
            if self.t[j][1] in ("(", "[", "{"):
                depth += 1
            elif self.t[j][1] in (")", "]", "}"):
                depth -= 1
            elif depth == 0 and self.t[j][1] in ("=", "+=", "-=", "|=", "&=", "<<=", ">>=", "*=", "/=", "^=", "%="):
                eq = j
                break
        rhs = i if eq is None else eq + 1
        try:
            v, j = self.expr(rhs)
            if j != end - 1:
                v = _UNK
        except _Unknown:
            v = _UNK
        if eq is not None:
            target = self.tok(i) if eq == i + 1 and self.kind(i) == "id" else None
            if target is not None:
                frame = self.frames[-1]
                if self.tok(eq) != "=":
                    try:
                        old = self.ident(target)
                        v = _UNK if v is _UNK else self.num(eval_compound(self.tok(eq), self.num(old), self.num(v)))
                    except _Unknown:
                        v = _UNK
                frame[target] = v
        return end

    def declaration(self, i: int) -> int:
        j = i
        while self.kind(j) == "id" and (self.kind(j + 1) == "id" or self.tok(j + 1) == "*"):
            j += 1
            while self.tok(j) == "*":
                j += 1
        type_text = " ".join(self.tok(x) for x in range(i, j))
        pointer = "*" in type_text
        end = self.skip(i)
        frame = self.frames[-1]
        while j < end - 1:
            while self.tok(j) == "*":
                j += 1
                pointer = True
            name = self.tok(j)
            if self.kind(j) != "id":
                raise _Unknown("declarator")
            j += 1
            value = _HeaderRef() if "mcuboot_img_header" in type_text and not pointer else _UNK
            if self.tok(j) == "[":
                j = self.close_of(j) + 1
                value = _UNK
            if self.tok(j) == "=":
                if self.tok(j + 1) == "{":
                    j = self.close_of(j + 1) + 1
                    value = _UNK
                else:
                    try:
                        value, j = self.expr(j + 1)
                    except _Unknown:
                        value = _UNK
                        j = self._next_declarator(j + 1, end)
            frame[name] = value
            if self.tok(j) == ",":
                j += 1
            elif j < end - 1:
                j = self._next_declarator(j, end)
                if self.tok(j) == ",":
                    j += 1
        return end

    def _next_declarator(self, j: int, end: int) -> int:
        depth = 0
        while j < end - 1:
            t = self.tok(j)
            if self.kind(j) == "op":
                if t in ("(", "[", "{"):
                    depth += 1
                elif t in (")", "]", "}"):
                    depth -= 1
                elif t == "," and depth == 0:
                    return j
            j += 1
        return j


def eval_compound(op: str, a: int, b: int) -> int:
    return {"+=": a + b, "-=": a - b, "|=": a | b, "&=": a & b, "^=": a ^ b,
            "<<=": a << b, ">>=": a >> b, "*=": a * b}.get(op, _UNK)


def _gate_program(code: str):
    """(tokens, (functions, global initialisers, defines, function-like macros))."""
    toks = _c_tokens(code)
    ev = _CEval(toks)
    funcs, globals_ = {}, {}
    i, stmt_start = 0, 0
    while i < len(toks):
        t, k = toks[i][1], toks[i][0]
        if k == "op" and t == "{":
            i = ev.close_of(i) + 1
            if ev.tok(i) == ";" or ev.tok(i) == ",":
                i += 1
            stmt_start = i
            continue
        if k == "op" and t == ";":
            i += 1
            stmt_start = i
            continue
        if k == "id" and ev.tok(i + 1) == "(" and t not in ("sizeof", "if", "while", "for", "switch", "return"):
            close = ev.close_of(i + 1)
            if ev.tok(close + 1) == "{" and i > stmt_start:
                params, cur = [], []
                for j in range(i + 2, close + 1):
                    if toks[j][1] in (",", ")") and toks[j][0] == "op":
                        ids = [x for x in cur if x[0] == "id"]
                        if ids and not (len(ids) == 1 and ids[0][1] == "void"):
                            params.append(ids[-1][1])
                        cur = []
                    else:
                        cur.append(toks[j])
                funcs[t] = (params, close + 1)
                i = ev.close_of(close + 1) + 1
                stmt_start = i
                continue
            i = close + 1
            continue
        if k == "op" and t == "=" and ev.kind(i - 1) == "id" and ev.tok(i + 1) != "{":
            j = i + 1
            while j < len(toks) and not (toks[j][0] == "op" and toks[j][1] in (";", ",")):
                j = ev.close_of(j) + 1 if toks[j][1] in ("(", "[") and toks[j][0] == "op" else j + 1
            globals_[toks[i - 1][1]] = (i + 1, j)
            i = j
            continue
        i += 1
    macros = set(re.findall(r"^[ \t]*#[ \t]*define[ \t]+(\w+)\(", blank_comments(code), re.MULTILINE))
    return toks, (funcs, globals_, _c_defines(code), macros)


_GATE_VERSIONS = [(0, 0, 0), (1, 0, 0), (1, 0, 1), (1, 1, 0), (1, 5, 0), (1, 9, 9), (2, 0, 0),
                  (2, 0, 1), (2, 1, 0), (2, 9, 9), (3, 0, 0), (0, 9, 9)]
_NEGATED_WORDS = ("not ", "n't", "skip", "reject", "abort", "cannot", "refus", "no update", "denied")


def _proceeds(events: list[str], marker: str) -> bool:
    return any(marker in e.lower() and not any(w in e.lower() for w in _NEGATED_WORDS) for e in events)


def _rejects(events: list[str]) -> bool:
    return any(re.search(r"reject|not newer", e.lower()) for e in events)


def version_gate_problems(code: str) -> list[str] | None:
    """Mismatches between main()'s accept/reject decision and a strict
    major-minor-revision comparison, over a grid of (offered, running) pairs.
    None when the decision could not be analysed."""
    try:
        toks, prog = _gate_program(code)
        funcs = prog[0]
    except _Unknown:
        return None
    if "main" not in funcs or not any(t[:2] == ("id", "offered") for t in toks):
        return None
    strings = " ".join(t[1].lower() for t in toks if t[0] == "str")
    marker = "proceed" if "proceed" in strings else "accept" if "accept" in strings else None
    if marker is None:
        return None

    def run(offered, running):
        r = _GateRun(toks, prog, offered, running)
        try:
            r.block(funcs["main"][1])
        except (_Return, _Stop):
            pass
        proceeds = _proceeds(r.events, marker)
        if not proceeds and not _rejects(r.events):
            raise _Unknown("left main() before the version decision")
        return proceeds, r.read_offered

    problems: list[str] = []
    try:
        reads_offered = False
        for running in _GATE_VERSIONS:
            got, ro = run((2, 0, 0), running)
            reads_offered |= ro
            if got != ((2, 0, 0) > running):
                problems.append(f"offered 2.0.0 vs running {'.'.join(map(str, running))}: {'proceeds' if got else 'rejects'}")
        if reads_offered and not problems:
            for offered in _GATE_VERSIONS:
                for running in _GATE_VERSIONS:
                    got, _ = run(offered, running)
                    if got != (offered > running):
                        problems.append(
                            f"offered {'.'.join(map(str, offered))} vs running {'.'.join(map(str, running))}: "
                            f"{'proceeds' if got else 'rejects'}"
                        )
    except _Unknown:
        return None
    return problems
