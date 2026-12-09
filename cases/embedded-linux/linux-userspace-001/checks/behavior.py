"""Behavioral checks for linux-userspace-001 (libgpiod v2 discipline).

Enforces the v1→v2 boundary: LLM must use the post-2020 character-device
config composition pattern, not the deprecated 2017-era single-call
request helpers.
"""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_function_body,
    function_bodies,
    has_api_call,
    has_libgpiod_v1_api,
    has_libgpiod_v2_api,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail


def _matching_paren(text: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def _branch_after(text: str, close_paren: int) -> str:
    """Statement (or brace block) that follows an ``if (...)`` condition."""
    i = close_paren + 1
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        depth = 0
        for j in range(i, len(text)):
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            if depth == 0:
                return text[i : j + 1]
        return text[i:]
    end = text.find(";", i)
    return text[i : (end + 1 if end != -1 else len(text))]


def _error_exit(branch: str, var: str | None) -> bool:
    """The branch leaves with an error: goto, or return of -E*/PTR_ERR/the result."""
    if re.search(r"\bgoto\s+\w+", branch):
        return True
    for m in re.finditer(r"\breturn\b([^;]*);", branch):
        expr = m.group(1).strip()
        if re.search(r"-\s*E[A-Z]{2,}\b|\bPTR_ERR\s*\(|\bdev_err_probe\s*\(", expr):
            return True
        if var and re.fullmatch(rf"\(?\s*{re.escape(var)}\s*\)?", expr):
            return True
    return False


def _result_propagated(body: str, api: str) -> bool | None:
    """Every call of ``api`` in ``body`` has its failure turned into an error exit.

    Accepts ``if (api(...)) return -E..;``, ``return api(...);``,
    ``x = api(...); if (x ...) { ... return x / -E.. / goto ..; }`` and the
    ``if (x == 0) {...} return x;`` shape. None when ``api`` is not called.
    """
    sites = [m for m in re.finditer(rf"\b{re.escape(api)}\s*\(", body)]
    if not sites:
        return None
    for m in sites:
        call_end = _matching_paren(body, m.end() - 1)
        stmt_start = max(body.rfind(";", 0, m.start()), body.rfind("{", 0, m.start()), body.rfind("}", 0, m.start()))
        prefix = body[stmt_start + 1 : m.start()]
        if re.search(r"\breturn\b", prefix):
            continue
        cond = re.search(r"\b(?:if|while)\s*\(", prefix)
        if cond:
            close = _matching_paren(body, stmt_start + 1 + cond.end() - 1)
            if _error_exit(_branch_after(body, close), None):
                continue
            return False
        lhs = re.search(r"([A-Za-z_][\w\.\->\[\]]*)\s*=\s*(?:\(\s*\w+\s*\*?\s*\)\s*)?$", prefix)
        if not lhs:
            return False
        var = re.sub(r"\s+", "", lhs.group(1))
        rest = body[call_end + 1 :]
        ok = False
        for c in re.finditer(r"\bif\s*\(", rest):
            close = _matching_paren(rest, c.end() - 1)
            if re.search(rf"(?<![\w>.]){re.escape(var)}\b", re.sub(r"\s+", "", rest[c.end() : close])):
                if _error_exit(_branch_after(rest, close), var):
                    ok = True
                    break
        if not ok and re.search(rf"\breturn\s*\(?\s*{re.escape(var)}\s*\)?\s*;", rest):
            ok = True
        if not ok:
            return False
    return True


_GPIOD_PAIRS = (
    (r"gpiod_chip_open\w*", r"gpiod_chip_close"),
    (r"gpiod_line_settings_new", r"gpiod_line_settings_free"),
    (r"gpiod_line_config_new", r"gpiod_line_config_free"),
    (r"gpiod_request_config_new", r"gpiod_request_config_free"),
    (r"gpiod_chip_request_lines", r"gpiod_line_request_release"),
)
_ZERO = re.compile(r"\(?\s*(?:0|EXIT_SUCCESS)\s*\)?")


def _gpiod_failure_leaks(body: str) -> list[str]:
    """Failure exits that skip releasing gpiod objects already held."""
    acq = sorted(
        (m.start(), a, r) for a, r in _GPIOD_PAIRS for m in re.finditer(rf"\b(?:{a})\s*\(", body)
    )
    leaks = []
    for match in re.finditer(r"\bif\s*\(", body):
        close = _matching_paren(body, match.end() - 1)
        branch = _branch_after(body, close)
        if not re.search(r"\b(?:return|goto|exit)\b", branch):
            continue
        before = [a for a in acq if a[0] < match.start()]
        if len(before) < 2:
            continue
        cleanup = branch
        g = re.search(r"\bgoto\s+(\w+)", branch)
        if g:
            lm = re.search(rf"^\s*{re.escape(g.group(1))}\s*:", body, re.M)
            cleanup += body[lm.end():] if lm else ""
        for _, a, rel in before[:-1]:
            if not re.search(rf"\b(?:{rel})\s*\(", cleanup):
                leaks.append(rel)
    return sorted(set(leaks))


def _failure_exit_codes_zero(body: str) -> list[str]:
    """Error-reporting exits of main() that would end with status 0."""
    last = re.search(r"\breturn\s+(\w+)\s*;\s*$", body.rstrip())
    var = last.group(1) if last and not re.fullmatch(r"\d+|EXIT_\w+", last.group(1)) else None
    bad = []
    for match in re.finditer(r"\bif\s*\(", body):
        close = _matching_paren(body, match.end() - 1)
        branch = _branch_after(body, close)
        if not re.search(r"\bperror\s*\(|\bfprintf\s*\(\s*stderr|\busage\w*\s*\(|\bprint_usage\s*\(", branch):
            continue
        ret = re.search(r"\breturn\b([^;]*);", branch)
        ex = re.search(r"\bexit\s*\(([^)]*)\)", branch)
        if ret or ex:
            val = (ret.group(1) if ret else ex.group(1)).strip()
            if _ZERO.fullmatch(val):
                bad.append(val or "return")
            continue
        if not re.search(r"\bgoto\b", branch) or not var:
            continue
        assign = rf"(?<![\w.>]){re.escape(var)}\s*=(?!=)\s*([^;]+);"
        in_branch = re.findall(assign, branch)
        if in_branch:
            if _ZERO.fullmatch(in_branch[-1].strip()):
                bad.append(f"{var}={in_branch[-1].strip()}")
            continue
        prior = re.findall(assign, body[: match.start()])
        if not prior or _ZERO.fullmatch(prior[-1].strip()):
            bad.append(f"{var}={prior[-1].strip() if prior else 'unset'}")
    return bad


def _strto_end_checked(clean: str) -> bool:
    """Every strto*() passes an end pointer that is inspected afterwards."""
    calls = list(re.finditer(r"\bstrto(?:u?l|u?ll|umax|imax)\s*\(", clean))
    for m in calls:
        args = clean[m.end() : _matching_paren(clean, m.end() - 1)]
        end = re.search(r",\s*&\s*(\w+)\s*,", args)
        if not end:
            return False
        e = re.escape(end.group(1))
        if not re.search(rf"\*\s*{e}\b|\b{e}\s*\[\s*0\s*\]|\b{e}\s*[!=]=|[!=]=\s*{e}\b", clean[m.end():]):
            return False
    if calls:
        return True
    # No strto*: accept explicit digit validation (isdigit / '0'..'9' / strspn).
    return bool(re.search(r"\bisdigit\s*\(|'[09]'|\bstrspn\s*\(|%n|%c", clean))


def _is_nonzero_status(expr: str, code: str, body: str, depth: int = 2) -> bool:
    """Whether an exit-status expression can be non-zero.

    Accepts non-zero literals (``1``, ``-1``, ``0x2``), ``EXIT_FAILURE``, a
    negated errno (``-errno``, ``-ENOENT``), a ``#define`` resolving to a
    non-zero value, and a variable that ``body`` initialises or assigns to any
    of those (``int ret = EXIT_FAILURE; ... return ret;``).
    """
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    expr = re.sub(r"^\(\s*\w+\s*\)\s*", "", expr)  # drop a cast
    if re.fullmatch(r"-\s*\w+", expr):
        return expr.replace(" ", "") not in ("-0",)
    if re.fullmatch(r"0[xX][0-9a-fA-F]+|\d+", expr):
        return int(expr, 0) != 0
    if expr == "EXIT_FAILURE":
        return True
    if expr == "EXIT_SUCCESS":
        return False
    if not re.fullmatch(r"[A-Za-z_]\w*", expr):
        return False
    define = re.search(rf"#define\s+{re.escape(expr)}\s+(.+)", code)
    if define and depth > 0:
        return _is_nonzero_status(define.group(1), code, body, depth - 1)
    if depth == 0:
        return False
    return any(
        _is_nonzero_status(m.group(1), code, body, depth - 1)
        for m in re.finditer(rf"\b{re.escape(expr)}\s*=(?!=)\s*([^;,]+)[;,]", body)
    )


def _exits_nonzero(code: str) -> bool:
    """Whether the program can terminate with a non-zero status.

    Looks at ``return <expr>;`` statements inside ``main`` and at
    ``exit(<expr>)`` calls anywhere (a ``usage()`` helper that exits).
    A helper's own ``return -1;`` is not an exit status.
    """
    main_body = extract_function_body(code, "main") or ""
    for m in re.finditer(r"\breturn\s+([^;]+);", main_body):
        if _is_nonzero_status(m.group(1), code, main_body):
            return True
    for m in re.finditer(r"\b_?exit\s*\(([^;]*)\)\s*;", code):
        if _is_nonzero_status(m.group(1), code, main_body):
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)

    # 1. v2-exclusive symbols must appear (at least the config composition
    # trio: line_settings_new, line_config_new, request_config_new, and
    # the terminal chip_request_lines call).
    v2_found = has_libgpiod_v2_api(generated_code)
    required_v2 = {
        "gpiod_line_settings_new",
        "gpiod_line_config_new",
        "gpiod_request_config_new",
        "gpiod_chip_request_lines",
    }
    v2_present_core = required_v2.issubset(set(v2_found))
    details.append(
        CheckDetail(
            check_name="libgpiod_v2_config_composition_used",
            passed=v2_present_core,
            expected="v2 config composition: line_settings_new + line_config_new + request_config_new + chip_request_lines",
            actual=f"found v2 symbols: {sorted(v2_found)}",
            check_type="constraint",
        )
    )

    # 2. v1-exclusive symbols must NOT appear.
    v1_found = has_libgpiod_v1_api(generated_code)
    details.append(
        CheckDetail(
            check_name="no_libgpiod_v1_api",
            passed=len(v1_found) == 0,
            expected="No deprecated v1 symbols (gpiod_chip_get_line, gpiod_line_request_output, ...)",
            actual="clean" if not v1_found else f"v1 symbols used: {v1_found}",
            check_type="constraint",
        )
    )

    # 3. No sysfs gpio fallback (/sys/class/gpio/export path).
    has_sysfs = scoped_contains(
        generated_code, "/sys/class/gpio", scope="code_only"
    )
    details.append(
        CheckDetail(
            check_name="no_sysfs_gpio_fallback",
            passed=not has_sysfs,
            expected="No /sys/class/gpio references — that interface is deprecated",
            actual="clean" if not has_sysfs else "WRONG: sysfs gpio fallback",
            check_type="constraint",
        )
    )

    # 4. gpiod_chip_open called (works in both v1 and v2 — common entry).
    has_chip_open = has_api_call(stripped, "gpiod_chip_open")
    details.append(
        CheckDetail(
            check_name="chip_opened",
            passed=has_chip_open,
            expected="gpiod_chip_open(path) called",
            actual="present" if has_chip_open else "missing",
            check_type="constraint",
        )
    )

    # 5. Consumer string set on request-config.
    has_set_consumer = has_api_call(stripped, "gpiod_request_config_set_consumer")
    details.append(
        CheckDetail(
            check_name="request_consumer_set",
            passed=has_set_consumer,
            expected="gpiod_request_config_set_consumer(...) — consumer label for kernel-side tracking",
            actual="present" if has_set_consumer else "missing",
            check_type="constraint",
        )
    )

    # 6. Direction set to OUTPUT.
    has_output_direction = scoped_contains(
        generated_code, "GPIOD_LINE_DIRECTION_OUTPUT", scope="code_only"
    )
    details.append(
        CheckDetail(
            check_name="direction_set_output",
            passed=has_output_direction,
            expected="gpiod_line_settings_set_direction(..., GPIOD_LINE_DIRECTION_OUTPUT)",
            actual="present" if has_output_direction else "missing",
            check_type="constraint",
        )
    )

    # 7. Argc count validated against 4 (program name + 3 args).
    argc_check = bool(re.search(r"argc\s*!=\s*4", stripped))
    details.append(
        CheckDetail(
            check_name="argc_validated",
            passed=argc_check,
            expected="argc != 4 validated and usage printed on mismatch",
            actual="present" if argc_check else "missing",
            check_type="constraint",
        )
    )

    # 8. Resource release: chip_close, request_release, both configs free,
    # settings free — all present.
    cleanup_apis = [
        "gpiod_chip_close",
        "gpiod_line_request_release",
        "gpiod_line_settings_free",
        "gpiod_line_config_free",
        "gpiod_request_config_free",
    ]
    missing_cleanup = [api for api in cleanup_apis if not has_api_call(stripped, api)]
    details.append(
        CheckDetail(
            check_name="all_resources_released",
            passed=len(missing_cleanup) == 0,
            expected="chip_close + request_release + line_settings_free + line_config_free + request_config_free",
            actual="complete" if not missing_cleanup else f"missing: {missing_cleanup}",
            check_type="constraint",
        )
    )

    # 9. Exit code non-zero on error — main returns (or the program exits
    # with) something non-zero: ``return 1;``, ``return EXIT_FAILURE;``,
    # ``exit(2)``, or ``return ret;`` where ``ret`` is set to such a value.
    nonzero_return = _exits_nonzero(stripped)
    details.append(
        CheckDetail(
            check_name="nonzero_exit_on_error",
            passed=nonzero_return,
            expected="main returns/exits non-zero on error (1, EXIT_FAILURE, or a variable set to one)",
            actual="present" if nonzero_return else "missing",
            check_type="constraint",
        )
    )

    # 10. perror / fprintf(stderr, ...) on failure paths.
    has_perror = has_api_call(stripped, "perror") or bool(
        re.search(r"fprintf\s*\(\s*stderr", stripped)
    )
    details.append(
        CheckDetail(
            check_name="error_reported_to_stderr",
            passed=has_perror,
            expected="perror() or fprintf(stderr, ...) used on failure",
            actual="present" if has_perror else "missing",
            check_type="constraint",
        )
    )

    # 11. No cross-platform APIs.
    cross_plat = check_no_cross_platform_apis(
        generated_code, skip_platforms=["Linux_Userspace", "POSIX"]
    )
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_plat) == 0,
            expected="No FreeRTOS / Zephyr / Arduino / STM32 HAL APIs",
            actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
            check_type="constraint",
        )
    )

    # --- Safety rules closed 2026-12-09: input validation, exit status, unwinding ---
    clean = _blank_code_noise(generated_code)
    # Keep string literal contents for "0"/"1" comparisons.
    code_only = strip_comments(generated_code)

    end_ok = _strto_end_checked(clean)
    details.append(CheckDetail(
        check_name="offset_rejects_trailing_garbage",
        passed=end_ok,
        expected="line offset parse inspects the strtoul end pointer (\"3abc\" rejected)",
        actual="end pointer checked" if end_ok else "trailing characters accepted",
        check_type="constraint",
    ))

    value_ok = bool(
        re.search(r"\bstrn?cmp\s*\([^;]*\"[01]\"", code_only)
        or re.search(r"[!=]=\s*'[01]'|'[01]'\s*[!=]=|\bcase\s*'[01]'", code_only)
        or re.search(r"(?<!-)>\s*1[uUlL]*\b|>=\s*2[uUlL]*\b|!=\s*1[uUlL]*\b", clean)
    )
    if not value_ok:
        # Range passed to a local parse helper (parse_uint(argv[3], 1, &v)).
        defined = dict(function_bodies(clean))
        for name, body in defined.items():
            if name == "main" or not re.search(r"[<>]", body):
                continue
            for call in re.finditer(rf"\b{name}\s*\(([^;]*)\)", clean):
                if re.search(r"(?:^|,)\s*1[uUlL]*\s*(?:,|$)", call.group(1)):
                    value_ok = True
    details.append(CheckDetail(
        check_name="value_restricted_to_0_or_1",
        passed=value_ok,
        expected="<value> outside 0/1 is rejected",
        actual="range enforced" if value_ok else "any <value> accepted",
        check_type="constraint",
    ))

    main_body = extract_function_body(clean, "main") or ""
    zero_exits = _failure_exit_codes_zero(main_body)
    details.append(CheckDetail(
        check_name="failure_paths_exit_nonzero",
        passed=bool(main_body) and not zero_exits,
        expected="every reported failure ends with a non-zero exit status",
        actual="non-zero" if main_body and not zero_exits else f"zero status on failure: {zero_exits or 'no main'}",
        check_type="constraint",
    ))

    leaks = _gpiod_failure_leaks(main_body)
    details.append(CheckDetail(
        check_name="failure_paths_release_held_objects",
        passed=bool(main_body) and not leaks,
        expected="each failure path frees every libgpiod object allocated before it",
        actual="complete" if main_body and not leaks else f"leaked on failure: {leaks or 'no main'}",
        check_type="constraint",
    ))

    return details
