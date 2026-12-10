"""Behavioral checks for OTA progress reporting."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import blank_comments, function_bodies, strip_comments


# --- control-flow helpers -------------------------------------------------
# Comments and string-literal contents are blanked with offsets preserved, so
# positions found in _clean(code) are valid in blank_comments(code) as well.
_EXIT_RE = re.compile(
    r"\b(?:return|goto|break|continue)\b|\bsys_reboot\s*\(|\bk_sleep\s*\(\s*K_FOREVER"
    r"|\bk_(?:panic|oops)\s*\("
)


def _clean(code: str) -> str:
    def _blank(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    text = blank_comments(code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + _blank(m)[2:] + '"', text)


def _close(text: str, i: int, op: str, cl: str) -> int:
    depth = 0
    for j in range(i, len(text)):
        if text[j] == op:
            depth += 1
        elif text[j] == cl:
            depth -= 1
            if depth == 0:
                return j
    return len(text)


def _stmt_end(text: str, i: int) -> int:
    """Index of the last character of the statement starting at ``i``."""
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        return _close(text, i, "{", "}")
    m = re.match(r"(if|while|for|switch)\s*\(", text[i:])
    if m:
        end = _stmt_end(text, _close(text, i + m.end() - 1, "(", ")") + 1)
        if m.group(1) == "if":
            e = re.match(r"\s*else\b", text[end + 1:])
            if e:
                end = _stmt_end(text, end + 1 + e.end())
        return end
    j = text.find(";", i)
    return len(text) if j == -1 else j


def _controls(body: str) -> list[tuple[str, int, int, int, int, int]]:
    """``(kind, cond_start, cond_end, then_start, then_end, end)`` per if/while/for."""
    out = []
    for m in re.finditer(r"\b(if|while|for)\s*\(", body):
        cs = m.end() - 1
        ce = _close(body, cs, "(", ")")
        ts = ce + 1
        while ts < len(body) and body[ts].isspace():
            ts += 1
        if m.group(1) == "while" and body[ts:ts + 1] == ";":
            out.append(("dowhile", cs, ce, ts, ts, ts))
            continue
        te = _stmt_end(body, ts)
        end = te
        if m.group(1) == "if":
            e = re.match(r"\s*else\b", body[te + 1:])
            if e:
                end = _stmt_end(body, te + 1 + e.end())
        out.append((m.group(1), cs, ce, ts, te, end))
    return out


def _guarded_at(body: str, q: int, is_guard, depth: int = 1) -> bool:
    """True when a condition accepted by ``is_guard`` controls whether ``q`` runs.

    ``q`` sits inside the guarded if/else or loop, after a guarded loop, or
    after a guarded if whose branch leaves (return/goto/break/continue/reboot).
    A guarded branch may instead set a flag (``reset = true``) that a later
    if tests before ``q``.
    """
    flags: list[tuple[str, int]] = []
    for kind, cs, ce, ts, te, end in _controls(body):
        if ce >= q or not is_guard(body, cs, ce):
            continue
        if kind == "if":
            if ts <= q <= end or (q > end and _EXIT_RE.search(body[ts:te + 1])):
                return True
            flags += [
                (f, ce) for f in re.findall(r"\b(\w+)\s*=\s*(?:true|1|-?\w+)\s*;", body[ts:te + 1])
            ]
        else:
            return True
    if depth > 0 and flags:
        def flag_guard(b: str, cs: int, ce: int) -> bool:
            return any(cs > after and re.search(rf"\b{f}\b", b[cs:ce + 1]) for f, after in flags)

        return _guarded_at(body, q, flag_guard, depth - 1)
    return False


def _bodies(code: str) -> dict[str, str]:
    return dict(function_bodies(_clean(code)))


def _reaching(bodies: dict[str, str], pattern: "re.Pattern[str]", depth: int = 2) -> set[str]:
    """Functions whose body matches ``pattern`` directly or through helpers."""
    out = {n for n, b in bodies.items() if pattern.search(b)}
    for _ in range(depth):
        out |= {
            n for n, b in bodies.items()
            if any(f != n and re.search(rf"\b{f}\s*\(", b) for f in out)
        }
    return out


def _sites(body: str, pattern: "re.Pattern[str]", funcs: set[str], own: str) -> list[int]:
    s = [m.start() for m in pattern.finditer(body)]
    for f in funcs - {own}:
        s += [m.start() for m in re.finditer(rf"\b{f}\s*\(", body)]
    return sorted(set(s))


def _result_guard(body: str, p_sites: list[int]):
    """is_guard accepting conditions that test the result of a call at p_sites."""
    vars_: list[tuple[str, int, int]] = []
    for p in p_sites:
        m = re.search(r"(\w+)\s*(?:\[[^\]]*\])?\s*=(?!=)[^;{}=]*$", body[:p])
        if m:
            end = body.find(";", p)
            again = re.compile(rf"\b{m.group(1)}\s*=(?!=)").search(body, end if end != -1 else p)
            vars_.append((m.group(1), p, again.start() if again else len(body)))

    def guard(b: str, cs: int, ce: int) -> bool:
        if any(cs <= p <= ce for p in p_sites):
            return True
        cond = b[cs:ce + 1]
        return any(p < cs < stop and re.search(rf"\b{v}\b", cond) for v, p, stop in vars_)

    return guard


def _referenced(bodies: dict[str, str], text: str, name: str) -> bool:
    return any(n != name and re.search(rf"\b{name}\b", b) for n, b in bodies.items()) or bool(
        re.search(rf"[=,{{]\s*&?\s*{name}\b", text)
    )


def _every_site_gated(code: str, later: "re.Pattern[str]", api: "re.Pattern[str]") -> bool:
    """Every site matching ``later`` runs only after a checked ``api`` result.

    Helpers are followed two levels. A site with no ``api`` call before it in
    its function is left to that function's callers; it fails only when
    nothing calls the function (main, callbacks) or the function reaches
    ``api`` only after the site.
    """
    text = _clean(code)
    bodies = dict(function_bodies(text))
    later_f = _reaching(bodies, later)
    api_f = _reaching(bodies, api)
    for name, body in bodies.items():
        p_sites = _sites(body, api, api_f, name)
        guard = _result_guard(body, p_sites)
        for q in _sites(body, later, later_f - api_f, name):
            if any(p < q for p in p_sites) and _guarded_at(body, q, guard):
                continue
            if p_sites:
                return False
            if not _referenced(bodies, text, name):
                return False
    return True
# --------------------------------------------------------------------------


def _call_result_checked(code: str, pattern: "re.Pattern[str]") -> bool:
    """Every call matching ``pattern`` has its result checked by a branch that leaves.

    Accepted: the call inside an if/while condition, or its variable tested
    by an if whose then/else branch returns/gotos/breaks, or the result
    (or its variable) returned to the caller.
    """
    for _name, body in function_bodies(_clean(code)):
        for m in pattern.finditer(body):
            p = m.start()
            st = max(body.rfind(c, 0, p) for c in ";{}") + 1
            if re.match(r"\s*return\b", body[st:p]):
                continue
            guard = _result_guard(body, [p])
            ok = any(
                ce >= p and guard(body, cs, ce)
                and (kind != "if" or _EXIT_RE.search(body[ts:end + 1]))
                for kind, cs, ce, ts, te, end in _controls(body)
            )
            if not ok:
                var = re.search(r"(\w+)\s*(?:\[[^\]]*\])?\s*=(?!=)[^;{}=]*$", body[:p])
                if var:
                    end = body.find(";", p)
                    again = re.compile(rf"\b{var.group(1)}\s*=(?!=)").search(body, end)
                    seg = body[p:again.start() if again else len(body)]
                    ok = bool(re.search(rf"\breturn\b[^;]*\b{var.group(1)}\b", seg))
            if not ok:
                return False
    return True


def _roots_safe(code: str, later: "re.Pattern[str]", site_ok) -> bool:
    """Every path from an uncalled function (main, callbacks) to ``later`` is safe.

    ``site_ok(body, q)`` judges one site; a helper whose own sites are all
    safe is a safe call. Vacuously true when nothing matches ``later``.
    """
    text = _clean(code)
    bodies = dict(function_bodies(text))
    later_f = _reaching(bodies, later)
    safe: set[str] = set()
    for _ in range(4):
        for name, body in bodies.items():
            if all(site_ok(body, q) for q in _sites(body, later, later_f - safe, name)):
                safe.add(name)
    roots = [n for n in later_f if not _referenced(bodies, text, n)] or list(later_f)
    return all(n in safe for n in roots)


def _branch_reaches(body: str, ts: int, end: int, target: "re.Pattern[str]", funcs: set[str]) -> bool:
    """The branch body[ts:end] reaches ``target``: directly, via a helper,
    via ``goto`` to a label that does, or by setting a flag a later if acts on."""
    hit = lambda s: bool(target.search(s)) or any(  # noqa: E731
        re.search(rf"\b{f}\s*\(", s) for f in funcs
    )
    branch = body[ts:end + 1]
    if hit(branch):
        return True
    for label in re.findall(r"\bgoto\s+(\w+)\s*;", branch):
        m = re.search(rf"^\s*{label}\s*:", body, re.MULTILINE)
        if m and hit(body[m.end():]):
            return True
    for flag in re.findall(r"\b(\w+)\s*=\s*(?:true|1|-\w+)\s*;", branch):
        for kind, cs, ce, ts2, te2, end2 in _controls(body):
            if cs > end and re.search(rf"\b{flag}\b", body[cs:ce + 1]) and hit(body[ts2:end2 + 1]):
                return True
    return False


def _num(code: str, expr: str) -> int | None:
    """Integer value of a literal, #define chain or sizeof of a sized array."""
    expr = expr.strip().strip("()").strip()
    for _ in range(4):
        if re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|\d+)[uUlL]*", expr):
            return int(expr.rstrip("uUlL"), 0)
        m = re.fullmatch(r"sizeof\s*\(?\s*(\w+)\s*\)?", expr)
        if m:
            d = re.search(rf"\b{m.group(1)}\s*\[\s*(\w+)\s*\]", strip_comments(code))
            if not d:
                return None
            expr = d.group(1)
            continue
        if re.fullmatch(r"\w+", expr):
            d = re.search(rf"#define\s+{expr}\s+\(?\s*(\w+)\s*\)?\s*$", code, re.MULTILINE)
            if not d:
                return None
            expr = d.group(1)
            continue
        return None
    return None


def _call_args(text: str, pattern: "re.Pattern[str]") -> list[list[str]]:
    out = []
    for m in pattern.finditer(text):
        i = text.find("(", m.start())
        j = _close(text, i, "(", ")")
        args, depth, cur = [], 0, ""
        for ch in text[i + 1:j]:
            if ch == "," and depth == 0:
                args.append(cur)
                cur = ""
                continue
            depth += {"(": 1, ")": -1}.get(ch, 0)
            cur += ch
        args.append(cur)
        out.append(args)
    return out


def _compare_polarity_ok(code: str, call: str = "memcmp") -> bool:
    """The branch taken on a digest/CRC mismatch returns an error, not 0."""
    text = _clean(code)
    for _name, body in function_bodies(text):
        sites = [m.start() for m in re.finditer(rf"\b{call}\s*\(", body)]
        if not sites:
            continue
        guard = _result_guard(body, sites)
        for kind, cs, ce, ts, te, _end in _controls(body):
            if kind != "if" or not guard(body, cs, ce):
                continue
            cond = re.sub(r"\s+", "", body[cs + 1:ce])
            if "&&" in cond or "||" in cond:
                continue
            if re.search(r"==|^!", cond):
                mismatch_branch = False
            elif re.search(r"!=|^\w*memcmp\(.*\)$", cond):
                mismatch_branch = True
            else:
                continue
            ret = re.search(r"\breturn\s*([^;]*);", body[ts:te + 1])
            if not ret:
                continue
            val = ret.group(1).strip().strip("()")
            negative = val.startswith("-")
            zero = val in ("0", "false")
            if (mismatch_branch and zero) or (not mismatch_branch and negative):
                return False
        for m in re.finditer(r"\breturn\s+([^;]*(?:==|!=)[^;]*\?[^;]*);", body):
            t = re.sub(r"\s+", "", m.group(1))
            tern = re.search(r"(==|!=)[\w()]*\)?\?\(?(-?\w+)\)?:\(?(-?\w+)", t)
            if tern:
                first = tern.group(2)
                if (tern.group(1) == "==") == first.startswith("-"):
                    return False
    return True


_UPGRADE = re.compile(r"\bboot_request_upgrade(?:_multi)?\s*\(")
_IMG_WRITE = re.compile(r"\bflash_img_buffered_write\s*\(")
# Aborting = erasing the partly written upload slot.
_ABORT = re.compile(r"\bboot_erase_img_bank\s*\(|\bflash_area_(?:erase|flatten)\s*\(")
_NARROW = r"(?:u?int(?:8|16)_t|u(?:8|16)|s(?:8|16)|(?:unsigned\s+|signed\s+)?(?:char|short)(?:\s+int)?)"


def _counter_vars(text: str) -> set[str]:
    """Variables passed as the received count or bumped by the chunk size."""
    out = set()
    for args in _call_args(text, re.compile(r"\breport_progress\s*\(")):
        if args and re.fullmatch(r"\s*\w+\s*", args[0]):
            out.add(args[0].strip())
    out |= set(re.findall(r"\b(\w+)\s*\+=\s*(?:CHUNK_SIZE|sizeof\s*\(?\s*\w+\s*\)?|\w*len\w*)", text))
    return out


def _counter_wide(code: str) -> bool:
    text = _clean(code)
    for v in _counter_vars(text):
        if re.search(rf"\b{_NARROW}\s+{v}\s*[=;,)]", text):
            return False
    return True


def _upgrade_after_write(code: str) -> bool:
    """boot_request_upgrade() is reached after the image write loop."""
    text = _clean(code)
    bodies = dict(function_bodies(text))
    w_f = _reaching(bodies, _IMG_WRITE)
    d_f = _reaching(bodies, _UPGRADE)
    for name, body in bodies.items():
        ws = _sites(body, _IMG_WRITE, w_f, name)
        ds = _sites(body, _UPGRADE, d_f, name)
        if ws and ds and min(ds) > max(ws):
            return True
    return False


def _write_failure_aborts(code: str) -> bool:
    """Every checked flash_img_buffered_write() failure erases the upload slot."""
    text = _clean(code)
    bodies = dict(function_bodies(text))
    abort_f = _reaching(bodies, _ABORT) - _reaching(bodies, _UPGRADE) - _reaching(bodies, _IMG_WRITE)
    aborts = lambda s: bool(_ABORT.search(s)) or any(  # noqa: E731
        re.search(rf"\b{f}\s*\(", s) for f in abort_f
    )
    found = False
    for name, body in bodies.items():
        p_sites = [m.start() for m in _IMG_WRITE.finditer(body)]
        if not p_sites:
            continue
        guard = _result_guard(body, p_sites)
        for kind, cs, ce, ts, te, end in _controls(body):
            if kind != "if" or not guard(body, cs, ce):
                continue
            cond = body[cs:ce + 1]
            if re.search(r"==\s*0|>=\s*0", cond):
                continue  # success branch
            found = True
            if aborts(body[ts:te + 1]):
                continue
            for label in re.findall(r"\bgoto\s+(\w+)\s*;", body[ts:te + 1]):
                lab = re.search(rf"^\s*{label}\s*:", body, re.MULTILINE)
                if lab and aborts(body[lab.end():]):
                    break
            else:
                callers = [b for n, b in bodies.items() if n != name and re.search(rf"\b{name}\s*\(", b)]
                if any(aborts(b) for b in callers):
                    continue
                return False
    return found


def _call_args_s(code: str, pattern: "re.Pattern[str]") -> list[list[str]]:
    return [[a.strip().strip("()").strip() for a in args] for args in _call_args(_clean(code), pattern)]


def _flushed(code: str) -> bool:
    """Some image write passes a flush argument that is not constant false."""
    return any(len(a) == 4 and a[3] not in ("false", "0") for a in _call_args_s(code, _IMG_WRITE))


def _upgrade_is_test(code: str) -> bool:
    calls = _call_args_s(code, _UPGRADE)
    return bool(calls) and all(
        a and a[-1] not in ("BOOT_UPGRADE_PERMANENT", "1", "true") for a in calls
    )


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate OTA progress reporting behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Total size known before the download loop
    # (LLM failure: computing or discovering total size inside the loop)
    total_def_pos = find_in_code(generated_code, "TOTAL_IMAGE_SIZE")
    if total_def_pos == -1:
        total_def_pos = find_in_code(generated_code, "total_size")
    loop_pos = find_in_code(generated_code, "for (") if scoped_contains(generated_code, 'for (', scope='code_only') else find_in_code(generated_code, "while (")
    details.append(
        CheckDetail(
            check_name="total_size_known_before_loop",
            passed=total_def_pos != -1 and (loop_pos == -1 or total_def_pos < loop_pos),
            expected="Total image size defined/known before the download loop",
            actual="correct" if (total_def_pos != -1 and (loop_pos == -1 or total_def_pos < loop_pos))
                   else "total size missing or defined inside loop",
            check_type="constraint",
        )
    )

    # Check 2: Progress reported inside the loop (after each chunk)
    # (LLM failure: reporting progress only at end)
    # Use rfind to find the last (call-site) occurrence, not the definition
    progress_pos = generated_code.rfind("report_progress")
    if progress_pos == -1:
        progress_pos = generated_code.lower().rfind("progress")
    details.append(
        CheckDetail(
            check_name="progress_inside_loop",
            passed=progress_pos != -1 and loop_pos != -1 and progress_pos > loop_pos,
            expected="Progress reported inside the download loop (after each chunk)",
            actual="correct" if (progress_pos != -1 and loop_pos != -1 and progress_pos > loop_pos)
                   else "progress missing or only at end of download",
            check_type="constraint",
        )
    )

    # Check 3: Division-by-zero guard before percentage
    # (LLM failure: dividing by total without checking for zero)
    has_zero_guard = (
        scoped_contains(generated_code, 'total == 0', scope='code_only')
        or scoped_contains(generated_code, 'total_size == 0', scope='code_only')
        or scoped_contains(generated_code, 'total > 0', scope='code_only')
        or scoped_contains(generated_code, '!= 0', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="div_zero_guard_active",
            passed=has_zero_guard,
            expected="Division-by-zero guard present before percentage calculation",
            actual="present" if has_zero_guard else "missing — divide by zero possible!",
            check_type="constraint",
        )
    )

    # Check 4: bytes_received counter uses a wide type (not uint8_t)
    # (LLM failure: using uint8_t which overflows at 256 bytes)
    has_narrow_counter = (
        scoped_contains(generated_code, 'uint8_t bytes_received', scope='code_only')
        or scoped_contains(generated_code, 'uint8_t received', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="counter_not_uint8",
            passed=not has_narrow_counter,
            expected="bytes_received is NOT uint8_t (would overflow at 256 bytes)",
            actual="correct (wide type)" if not has_narrow_counter
                   else "WRONG — uint8_t overflows on images > 255 bytes!",
            check_type="constraint",
        )
    )

    # Check 5: the image is marked for a test boot only after the write loop
    _add_upgrade_ok = _upgrade_after_write(generated_code)
    details.append(
        CheckDetail(
            check_name="upgrade_after_loop",
            passed=_add_upgrade_ok,
            expected="boot_request_upgrade() called after the download loop completes",
            actual="correct" if _add_upgrade_ok else "missing or called before the loop ends",
            check_type="constraint",
        )
    )

    # Check 6: a failed chunk write erases the partly written slot
    # (LLM failure: only happy path — partial image left behind)
    aborts = _write_failure_aborts(generated_code)
    details.append(
        CheckDetail(
            check_name="abort_on_write_error",
            passed=aborts,
            expected="boot_erase_img_bank(flash_img_get_upload_slot()) on a write error",
            actual="present" if aborts else "missing (partial image left in the slot)",
            check_type="constraint",
        )
    )

    # Check 7: every flash_img_buffered_write() result is checked and a
    # failure leaves the loop
    write_checked = bool(_IMG_WRITE.search(_clean(generated_code))) and _call_result_checked(
        generated_code, _IMG_WRITE
    )
    details.append(
        CheckDetail(
            check_name="write_error_checked_in_loop",
            passed=write_checked,
            expected="flash_img_buffered_write() result checked inside the loop; failure returns",
            actual="present" if write_checked else "missing (write errors in loop ignored!)",
            check_type="constraint",
        )
    )

    # Check 8: bytes_received accumulates correctly (size_t or similar wide type)
    # (LLM failure: using int instead of size_t — sign mismatch with size comparisons)
    has_size_t_counter = (
        scoped_contains(generated_code, 'size_t bytes_received', scope='code_only')
        or scoped_contains(generated_code, 'uint32_t bytes_received', scope='code_only')
        or scoped_contains(generated_code, 'size_t received', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="counter_uses_size_t",
            passed=has_size_t_counter,
            expected="bytes_received uses size_t or uint32_t (not int or uint8_t)",
            actual="correct" if has_size_t_counter else "wrong type or missing (counter may overflow/mismatch)",
            check_type="constraint",
        )
    )

    # Safety-rule checks (2026-12 hardening).
    def _add(name: str, ok: bool, expected: str, bad: str) -> None:
        details.append(CheckDetail(
            check_name=name, passed=ok, expected=expected,
            actual="ok" if ok else bad, check_type="constraint",
        ))

    _add(
        "received_counter_not_narrow",
        _counter_wide(generated_code),
        "the received-bytes counter is size_t (not uint8_t/uint16_t)",
        "received-bytes counter is 8/16-bit and wraps on a 64 KiB image",
    )
    _add(
        "last_chunk_flushed",
        _flushed(generated_code),
        "flash_img_buffered_write(..., true) flushes the last chunk",
        "flush is never set: the buffered tail of the image is never written",
    )
    _add(
        "upgrade_requested_as_test",
        _upgrade_is_test(generated_code),
        "boot_request_upgrade(BOOT_UPGRADE_TEST)",
        "permanent upgrade requested (no rollback possible) or upgrade missing",
    )
    _add(
        "init_and_upgrade_results_checked",
        all(
            bool(p.search(_clean(generated_code))) and _call_result_checked(generated_code, p)
            for p in (re.compile(r"\bflash_img_init\w*\s*\("), _UPGRADE)
        ),
        "flash_img_init() and boot_request_upgrade() results checked; failure returns",
        "an init or upgrade-request failure is ignored",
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
