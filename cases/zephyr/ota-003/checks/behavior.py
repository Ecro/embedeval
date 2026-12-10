"""Behavioral checks for flash_img DFU write (Zephyr flash_img + MCUboot)."""

import re

from embedeval.check_utils import (
    blank_comments,
    check_no_cross_platform_apis,
    function_bodies,
    ordered_in_call_flow,
    resolve_define,
    strip_string_literals,
)
from embedeval.models import CheckDetail


# ---- shared flow helpers (local copy; keep in sync across cases) ----
def _blank(code: str) -> str:
    """Comments and string-literal contents blanked, offsets preserved."""
    code = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: re.sub(r"[^\n]", " ", m.group(0)), code)


def _match_close(code: str, pos: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for i in range(pos, len(code)):
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _stmt_span(code: str, start: int) -> tuple[int, int]:
    """Span of the statement starting at ``start`` (a block or up to ';')."""
    m = re.compile(r"\s*").match(code, start)
    s = m.end() if m else start
    if s < len(code) and code[s] == "{":
        return s, _match_close(code, s, "{", "}") + 1
    m = re.match(r"(?:if|while|for)\s*\(", code[s:])
    if m:
        close = _match_close(code, s + m.end() - 1, "(", ")")
        _, end = _stmt_span(code, close + 1)
        e = re.match(r"\s*else\b", code[end:])
        if e:
            _, end = _stmt_span(code, end + e.end())
        return s, end
    semi = code.find(";", s)
    return s, (semi + 1 if semi != -1 else len(code))


def _if_branches(code: str, pred) -> list[tuple[int, int, int]]:
    """(if_start, body_start, body_end) for each ``if (cond)`` whose condition text satisfies pred."""
    out = []
    for m in re.finditer(r"\bif\s*\(", code):
        close = _match_close(code, m.end() - 1, "(", ")")
        if pred(code[m.end():close]):
            b0, b1 = _stmt_span(code, close + 1)
            out.append((m.start(), b0, b1))
    return out


def _leaves(text: str) -> bool:
    return bool(re.search(r"\b(?:return|goto|break)\b", text))


def _result_checked(code: str, api: str, need_exit: bool = True) -> bool:
    """Every call of ``api`` has its result tested by an if that (optionally) leaves the path."""
    b = _blank(code)
    calls = [m for m in re.finditer(rf"\b{api}\s*\(", b)]
    if not calls:
        return True
    for c in calls:
        line_start = b.rfind(";", 0, c.start())
        line_start = max(line_start, b.rfind("{", 0, c.start()), b.rfind("}", 0, c.start()))
        prefix = b[line_start + 1:c.start()]
        ok = False
        if re.search(r"\b(?:if|while)\s*\(", prefix) or re.search(r"\breturn\b", prefix):
            # call inside a condition or returned directly
            if re.search(r"\breturn\b", prefix):
                ok = True
            else:
                m = list(re.finditer(r"\b(?:if|while)\s*\(", prefix))[-1]
                open_p = line_start + 1 + m.end() - 1
                close = _match_close(b, open_p, "(", ")")
                _, end = _stmt_span(b, close + 1)
                ok = (not need_exit) or _leaves(b[close + 1:end])
        else:
            v = re.search(r"([\w.>\[\]-]+)\s*=\s*(?:\([^)]*\)\s*)?$", prefix)
            if v:
                var = re.escape(v.group(1))
                call_end = _match_close(b, c.end() - 1, "(", ")")
                rest = b[call_end:]
                # first if that tests var, before var is reassigned
                reassign = re.search(rf"(?<![\w.>]){var}\s*=(?!=)", rest)
                limit = reassign.start() if reassign else len(rest)
                for ifs, b0, b1 in _if_branches(rest, lambda cond: re.search(rf"(?<![\w.>]){var}\b", cond) is not None):
                    if ifs > limit:
                        break
                    ok = (not need_exit) or _leaves(rest[b0:b1])
                    break
        if not ok:
            return False
    return True
# ---- end helpers ----


_WRITE_API = "flash_img_buffered_write"
_WRITE = re.compile(rf"\b{_WRITE_API}\s*\(")
_UPGRADE = re.compile(r"\bboot_request_upgrade(?:_multi)?\s*\(")
# Aborting = erasing the partly written upload slot.
_ABORT = re.compile(r"\bboot_erase_img_bank\s*\(|\bflash_area_(?:erase|flatten)\s*\(")


def _call_args(text: str, pattern: "re.Pattern[str]") -> list[tuple[int, list[str]]]:
    """(offset, top-level argument strings) for every call matching ``pattern``."""
    out = []
    for m in pattern.finditer(text):
        i = text.find("(", m.start())
        j = _match_close(text, i, "(", ")")
        args, depth, cur = [], 0, ""
        for ch in text[i + 1:j]:
            if ch == "," and depth == 0:
                args.append(cur.strip())
                cur = ""
                continue
            depth += {"(": 1, ")": -1}.get(ch, 0)
            cur += ch
        args.append(cur.strip())
        out.append((m.start(), args))
    return out


def _const_value(code: str, arg: str) -> int | None:
    """0/1 for false/true/BOOT_UPGRADE_*/literals/#defines; None when unknown."""
    arg = arg.strip().strip("()").strip()
    known = {"false": 0, "true": 1, "BOOT_UPGRADE_TEST": 0, "BOOT_UPGRADE_PERMANENT": 1}
    if arg in known:
        return known[arg]
    if re.fullmatch(r"\d+[uU]?", arg):
        return int(arg.rstrip("uU"))
    if re.fullmatch(r"[A-Za-z_]\w*", arg):
        m = re.search(rf"#define\s+{arg}\s+\(?\s*(\w+)\s*\)?\s*$", code, re.MULTILINE)
        if m and m.group(1) != arg:
            return _const_value(code, m.group(1))
        return resolve_define(code, arg)
    return None


def _loop_spans(text: str) -> list[tuple[int, int]]:
    out = []
    for m in re.finditer(r"\b(?:for|while)\s*\(", text):
        close = _match_close(text, m.end() - 1, "(", ")")
        b0, b1 = _stmt_span(text, close + 1)
        out.append((b0, b1))
    for m in re.finditer(r"\bdo\s*\{", text):
        b0 = m.end() - 1
        out.append((b0, _match_close(text, b0, "{", "}") + 1))
    return out


def _flushed(code: str) -> bool:
    """Some write passes a flush argument that is not constant false."""
    text = _blank(code)
    return any(
        len(args) == 4 and _const_value(code, args[3]) != 0
        for _pos, args in _call_args(text, _WRITE)
    )


def _flush_only_last(code: str) -> bool:
    """No write inside a loop passes a constant ``true`` flush (flushing every chunk)."""
    text = _blank(code)
    loops = _loop_spans(text)
    for pos, args in _call_args(text, _WRITE):
        if len(args) == 4 and _const_value(code, args[3]) == 1 and any(a <= pos < b for a, b in loops):
            return False
    return True


def _upgrade_is_test(code: str) -> bool:
    """boot_request_upgrade() asks for a test (revertible) swap, not a permanent one."""
    text = _blank(code)
    calls = _call_args(text, _UPGRADE)
    for _pos, args in calls:
        if not args:
            return False
        mode = args[-1]
        if _const_value(code, mode) == 1:
            return False
    return bool(calls)


def _upgrade_after_writes(code: str) -> bool:
    """boot_request_upgrade() runs after the last chunk write.

    Decided per function (comments and strings ignored); when no function
    holds both, fall back to helper-aware call flow.
    """
    has_upgrade = False
    for _name, body in function_bodies(_blank(code)):
        writes = [m.start() for m in _WRITE.finditer(body)]
        ups = [m.start() for m in _UPGRADE.finditer(body)]
        has_upgrade = has_upgrade or bool(ups)
        if writes and ups:
            return min(ups) > max(writes)
    return has_upgrade and ordered_in_call_flow(
        code, [_WRITE_API], ["boot_request_upgrade", "boot_request_upgrade_multi"]
    )


def _balanced_end(text: str, pos: int, open_ch: str, close_ch: str) -> int:
    """Index just past the bracket matching ``text[pos] == open_ch``."""
    depth = 0
    for i in range(pos, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _statement_end(text: str, pos: int) -> int:
    """End of the statement (braced block or single statement) at ``pos``."""
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "{":
        return _balanced_end(text, pos, "{", "}")
    end = text.find(";", pos)
    return len(text) if end == -1 else end + 1


def _error_branch(text: str, call_pos: int) -> str:
    """The first ``if`` statement at/after a call, plus its ``else`` branch.

    Searching starts at the beginning of the call's statement, so
    ``if (api(...) < 0) {`` is found as well as ``ret = api(...); if (ret)``.
    """
    stmt_start = max(text.rfind(ch, 0, call_pos) for ch in ";{}") + 1
    m = re.compile(r"\bif\s*\(").search(text, stmt_start)
    if not m:
        return ""
    cond_end = _balanced_end(text, m.end() - 1, "(", ")")
    end = _statement_end(text, cond_end)
    tail = re.match(r"\s*else\b", text[end:])
    if tail:
        end = _statement_end(text, end + tail.end())
    return text[m.start():end]


def _reaches_abort(text: str, block: str, bodies: dict[str, str], depth: int) -> bool:
    """``block`` erases the upload slot, directly, via a helper, or a goto."""
    if _ABORT.search(block):
        return True
    for label in re.findall(r"\bgoto\s+(\w+)\s*;", block):
        lab = re.search(rf"^\s*{label}\s*:", text, re.MULTILINE)
        if lab and _ABORT.search(text[lab.end():lab.end() + 400]):
            return True
    if depth > 0:
        for name in re.findall(r"\b(\w+)\s*\(", block):
            if name in bodies and _reaches_abort(text, bodies[name], bodies, depth - 1):
                return True
    return False


def _failure_aborts(code: str, api: str, depth: int = 2) -> bool:
    """The error branch after the first call of ``api`` erases the slot.

    If ``api`` is wrapped in a helper whose own branch only propagates the
    error, the caller's branch for that helper is examined instead.
    """
    text = strip_string_literals(blank_comments(code))
    bodies = dict(function_bodies(text))
    for name, body in bodies.items():
        m = re.search(rf"\b{re.escape(api)}\s*\(", body)
        if not m:
            continue
        if _reaches_abort(text, _error_branch(body, m.start()), bodies, 2):
            return True
        if depth > 0 and name != "main" and name != api:
            return _failure_aborts(code, name, depth - 1)
        return False
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate flash_img DFU behavioral properties."""
    details: list[CheckDetail] = []

    def _add(name: str, ok: bool, expected: str, bad: str) -> None:
        details.append(CheckDetail(
            check_name=name, passed=ok, expected=expected,
            actual="ok" if ok else bad, check_type="constraint",
        ))

    # Check 1: init before write (mandatory ordering)
    _add(
        "init_before_write",
        ordered_in_call_flow(generated_code, ["flash_img_init", "flash_img_init_id"], [_WRITE_API]),
        "flash_img_init() before flash_img_buffered_write()",
        "wrong order or missing",
    )

    # Check 2: the upgrade is requested only after all writes
    # (LLM failure: never marking the image, or marking it before it is written)
    _add(
        "upgrade_after_writes",
        _upgrade_after_writes(generated_code),
        "boot_request_upgrade() called after all chunks are written",
        "upgrade missing or requested before the image is written",
    )

    # Check 3: the last chunk is flushed (otherwise the buffered tail never
    # reaches flash and MCUboot tests a truncated image)
    _add(
        "last_chunk_flushed",
        _flushed(generated_code),
        "flash_img_buffered_write(..., true) flushes the last chunk",
        "flush is never set: the buffered tail of the image is never written",
    )
    _add(
        "flush_only_last",
        _flush_only_last(generated_code),
        "flush = true only for the last chunk, not on every write in the loop",
        "every chunk in the loop is written with flush = true",
    )

    # Check 4: test swap, so MCUboot can revert an image that is never confirmed
    _add(
        "upgrade_requested_as_test",
        _upgrade_is_test(generated_code),
        "boot_request_upgrade(BOOT_UPGRADE_TEST)",
        "permanent upgrade requested (no rollback possible) or upgrade missing",
    )

    # Check 5: an aborted update erases the partly written slot
    has_abort = bool(_ABORT.search(_blank(generated_code)))
    _add(
        "abort_on_error",
        has_abort,
        "boot_erase_img_bank(flash_img_get_upload_slot()) on the error path",
        "missing (partial image left in the upload slot)",
    )

    # Check 6: every write result is tested and a failure leaves the path
    _add(
        "write_error_handling",
        bool(_WRITE.search(_blank(generated_code))) and _result_checked(generated_code, _WRITE_API),
        "Every flash_img_buffered_write() result checked; failure returns",
        "write errors ignored, or the update continues after a failed write",
    )

    # Check 7/8: a failed write / upgrade request erases the slot (in its own
    # error branch, via a helper or a goto)
    for api, name in (
        (_WRITE_API, "write_failure_aborts"),
        ("boot_request_upgrade", "upgrade_failure_aborts"),
    ):
        _add(
            name,
            _failure_aborts(generated_code, api),
            f"error branch after {api}() erases the upload slot",
            f"{api}() failure leaves a partial image behind",
        )

    # Check 9/10: init and upgrade results are tested; failure returns
    for api, name, label in (
        ("flash_img_init", "init_result_checked", "flash_img_init()"),
        ("boot_request_upgrade", "upgrade_result_checked", "boot_request_upgrade()"),
    ):
        _add(
            name,
            bool(re.search(rf"\b{api}\s*\(", _blank(generated_code))) and _result_checked(generated_code, api),
            f"{label} result tested and the failure path returns",
            f"{label} result ignored",
        )

    # Check 11: reboot only after the upgrade was requested
    _add(
        "reboot_after_upgrade",
        ordered_in_call_flow(generated_code, ["boot_request_upgrade"], ["sys_reboot"]),
        "sys_reboot() after boot_request_upgrade()",
        "reboot before the image is marked, or missing",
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
