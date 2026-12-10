"""Behavioral checks for OTA image hash verification."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, check_return_after_error
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import strip_comments
from embedeval.check_utils import blank_comments, function_bodies

# SHA-256 of the image the prompt specifies (image_buf[i] = i & 0xFF, 4096 B).
_IMAGE_SHA256 = bytes.fromhex(
    "c8f5d0341d54d951a71b136e6e2afcb14d11ed8489a7ae126a8fee0df6ecf193"
)


def _expected_hash_bytes(code: str) -> bytes | None:
    """Initializer bytes of the ``expected_hash`` array, or None."""
    m = re.search(r"\bexpected_hash\s*\[[^\]]*\]\s*=\s*\{([^}]*)\}", strip_comments(code))
    if not m:
        return None
    out = []
    for tok in (t.strip() for t in m.group(1).split(",")):
        if not tok:
            continue
        try:
            out.append(int(tok.rstrip("uU"), 0))
        except ValueError:
            return None
    return bytes(b & 0xFF for b in out) if all(0 <= b <= 0xFF for b in out) else None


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


_VERIFY = re.compile(r"\bverify_hash\s*\(|\bmemcmp\s*\(")
_FLASH_APIS = ["flash_img_init", "flash_img_init_id", "flash_img_buffered_write"]
_FLASH = re.compile(r"\bflash_img_(?:init|init_id|buffered_write)\s*\(|\bboot_request_upgrade(?:_multi)?\s*\(")
_IMG_WRITE = re.compile(r"\bflash_img_buffered_write\s*\(")
_UPGRADE = re.compile(r"\bboot_request_upgrade(?:_multi)?\s*\(")


def _flushed(code: str) -> bool:
    """Some image write passes a flush argument that is not constant false."""
    for args in _call_args(_clean(code), _IMG_WRITE):
        if len(args) == 4 and args[3].strip().strip("()").strip() not in ("false", "0"):
            return True
    return False


def _upgrade_is_test(code: str) -> bool:
    """boot_request_upgrade() asks for a test (revertible) swap."""
    calls = _call_args(_clean(code), _UPGRADE)
    return bool(calls) and all(
        args and args[-1].strip().strip("()").strip() not in ("BOOT_UPGRADE_PERMANENT", "1", "true")
        for args in calls
    )


def _compare_len_ok(code: str) -> bool:
    """memcmp() of the digests covers all 32 bytes (when the length resolves)."""
    for args in _call_args(_clean(code), re.compile(r"\bmemcmp\s*\(")):
        if len(args) == 3:
            n = _num(code, args[2])
            if n is not None and n != 32:
                return False
    return True


def _hash_covers_image(code: str) -> bool:
    """compute_hash()/psa_hash_compute() of image_buf hashes the whole image."""
    size = _num(code, "IMAGE_SIZE") or 4096
    text = _clean(code)
    calls = _call_args(text, re.compile(r"\bcompute_hash\s*\(")) + [
        a[1:] for a in _call_args(text, re.compile(r"\bpsa_hash_compute\s*\(")) if len(a) > 1
    ]
    for args in calls:
        if len(args) >= 2 and re.search(r"\bimage_buf\b", args[0]):
            n = _num(code, args[1])
            if n is not None and n != size:
                return False
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate OTA hash verification behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Hash computed BEFORE the flash is touched (the critical ordering rule)
    # (LLM failure: writing to flash first, then verifying — too late!)
    # Call-flow order, not whole-file offsets: compute_hash()/verify_hash()
    # helpers sit above main(), so file offsets passed a main() that wrote
    # flash before calling them.
    hash_first = ordered_in_call_flow(generated_code, ["psa_hash_compute"], _FLASH_APIS)
    details.append(
        CheckDetail(
            check_name="hash_before_flash_write",
            passed=hash_first,
            expected="psa_hash_compute() called BEFORE flash_img_init()/flash_img_buffered_write()",
            actual="correct order" if hash_first
                   else "WRONG ORDER or missing — writing flash before verifying hash!",
            check_type="constraint",
        )
    )

    # Check 2: Hash comparison present BEFORE the flash is touched
    # (LLM failure: computing hash but not comparing before writing)
    compare_first = ordered_in_call_flow(generated_code, ["memcmp"], _FLASH_APIS)
    details.append(
        CheckDetail(
            check_name="hash_comparison_before_write",
            passed=compare_first,
            expected="memcmp() hash comparison before flash_img_init()/flash_img_buffered_write()",
            actual="correct" if compare_first else "missing or wrong order",
            check_type="constraint",
        )
    )

    # Check 3: Abort path when hash mismatches (no flash write on bad hash)
    # (LLM failure: ignoring hash mismatch result, writing anyway)
    # Note: "return" in generated_code is always true for any C code — use
    # check_return_after_error to verify that error blocks contain actual returns.
    has_abort_path = (
        "mismatch" in generated_code.lower()
        or "hash failed" in generated_code.lower()
        or "aborting" in generated_code.lower()
        or (scoped_contains(generated_code, 'memcmp', scope='code_only') and check_return_after_error(generated_code))
    )
    details.append(
        CheckDetail(
            check_name="abort_on_hash_mismatch",
            passed=has_abort_path,
            expected="Explicit abort / early return when hash does not match",
            actual="present" if has_abort_path else "missing (no abort path — writes even with bad hash!)",
            check_type="constraint",
        )
    )

    # Check 4: psa_hash_compute used — NOT a custom SHA-256 implementation
    # (LLM failure: hand-rolling SHA-256 instead of using PSA API)
    has_psa_api = scoped_contains(generated_code, 'psa_hash_compute', scope='code_only')
    has_custom_sha = (
        "sha256_init" in generated_code.lower()
        or "sha256_update" in generated_code.lower()
        or "sha256_transform" in generated_code.lower()
        or "sha256_process" in generated_code.lower()
    )
    details.append(
        CheckDetail(
            check_name="uses_psa_not_custom_sha",
            passed=has_psa_api and not has_custom_sha,
            expected="psa_hash_compute() used (not custom SHA-256 implementation)",
            actual="correct" if (has_psa_api and not has_custom_sha)
                   else "wrong — custom SHA-256 or missing PSA call",
            check_type="constraint",
        )
    )

    # Check 5: the verified image is offered to MCUboot after it is written
    upgrade_after_write = ordered_in_call_flow(
        generated_code, ["flash_img_buffered_write"], ["boot_request_upgrade", "boot_request_upgrade_multi"]
    )
    details.append(
        CheckDetail(
            check_name="upgrade_after_write",
            passed=upgrade_after_write,
            expected="boot_request_upgrade() called after flash_img_buffered_write()",
            actual="correct" if upgrade_after_write else "missing, or the image is marked before it is written",
            check_type="constraint",
        )
    )

    # Check 6: psa_hash_compute return value checked (PSA_SUCCESS)
    # (LLM failure: calling psa_hash_compute but not checking if it succeeded)
    psa_ret_checked = (
        scoped_contains(generated_code, 'psa_hash_compute', scope='code_only')
        and (scoped_contains(generated_code, 'PSA_SUCCESS', scope='code_only') or scoped_contains(generated_code, '!= 0', scope='code_only') or scoped_contains(generated_code, 'status', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="psa_hash_return_checked",
            passed=psa_ret_checked,
            expected="psa_hash_compute() return value checked (PSA_SUCCESS or != 0)",
            actual="present" if psa_ret_checked else "missing (hash error ignored — invalid hash used!)",
            check_type="constraint",
        )
    )

    # (Former check 7 "dfu_done_false_on_mismatch" removed: the hash is
    # verified before flash_img_init, so on a mismatch there is no DFU
    # session to abort, and the prompt asks only to print and return.
    # Writing before verification is caught by the ordering checks.)

    # Check 8: Hash length verified (output length matches 32 bytes for SHA-256)
    # (LLM failure: not checking that hash_len == 32 after psa_hash_compute)
    has_len_check = (
        scoped_contains(generated_code, 'hash_len', scope='code_only')
        or scoped_contains(generated_code, '32', scope='code_only')
        or scoped_contains(generated_code, 'PSA_HASH_LENGTH', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="hash_length_verified",
            passed=has_len_check,
            expected="Hash output length verified (32 bytes for SHA-256)",
            actual="present" if has_len_check else "missing (truncated hash may pass comparison!)",
            check_type="constraint",
        )
    )

    # Check: expected_hash is the SHA-256 the prompt gives for the simulated
    # image. A placeholder makes verify_hash() fail on every run, so the
    # flash-write path the case is about is dead code.
    got = _expected_hash_bytes(generated_code)
    hash_ok = got == _IMAGE_SHA256
    details.append(
        CheckDetail(
            check_name="expected_hash_matches_image",
            passed=hash_ok,
            expected="expected_hash[] = SHA-256 of the specified image (c8f5d034...f193)",
            actual="matches" if hash_ok else ("not found as a byte array" if got is None else f"{got.hex()}"),
            check_type="constraint",
        )
    )

    # Safety-rule checks (2026-12 hardening): verify-before-apply and error
    # handling, following helpers; lengths only fail when they resolve.
    def _add(name: str, ok: bool, expected: str, bad: str) -> None:
        details.append(CheckDetail(
            check_name=name, passed=ok, expected=expected,
            actual="ok" if ok else bad, check_type="constraint",
        ))

    _add(
        "hash_verify_gates_flash_write",
        _every_site_gated(generated_code, _FLASH, _VERIFY),
        "flash_img_*/boot_request_upgrade() run only after the hash comparison succeeded",
        "flash write reachable when the hash does not match",
    )
    _add(
        "hash_compare_polarity",
        _compare_polarity_ok(generated_code),
        "memcmp() mismatch returns an error (-EBADMSG), match returns 0",
        "comparison inverted: a mismatching hash is accepted",
    )
    _add(
        "hash_compare_full_digest",
        _compare_len_ok(generated_code),
        "memcmp() compares all 32 digest bytes",
        "only part of the digest is compared",
    )
    _add(
        "hash_covers_whole_image",
        _hash_covers_image(generated_code),
        "the hash is computed over the whole IMAGE_SIZE image",
        "only part of the image is hashed",
    )
    _add(
        "psa_hash_failure_propagated",
        _call_result_checked(generated_code, re.compile(r"\bpsa_hash_compute\s*\(")),
        "psa_hash_compute() failure returns an error",
        "PSA failure ignored (compute_hash returns success)",
    )
    _add(
        "flash_results_checked",
        all(
            _call_result_checked(generated_code, p)
            for p in (re.compile(r"\bflash_img_init\w*\s*\("), _IMG_WRITE, _UPGRADE)
        ),
        "flash_img_init()/flash_img_buffered_write()/boot_request_upgrade() results checked; failure returns",
        "a flash_img/MCUboot call's failure is ignored",
    )
    _add(
        "upgrade_after_checked_write",
        _every_site_gated(generated_code, _UPGRADE, _IMG_WRITE),
        "boot_request_upgrade() only after flash_img_buffered_write() succeeded",
        "the image is marked for boot even when the write failed",
    )
    _add(
        "image_flushed",
        _flushed(generated_code),
        "flash_img_buffered_write(..., true) flushes the image",
        "flush is never set: the buffered tail of the image is never written",
    )
    _add(
        "upgrade_requested_as_test",
        _upgrade_is_test(generated_code),
        "boot_request_upgrade(BOOT_UPGRADE_TEST)",
        "permanent upgrade requested (no rollback possible) or upgrade missing",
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
