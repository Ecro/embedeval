"""Behavioral checks for custom sensor driver with I2C backend."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code
from embedeval.check_utils import extract_function_body, function_bodies
import re
from embedeval.check_utils import blank_comments


# --- safety rules (seeded-bug audit 2026-12, round 2): registration pointers ---

# Position of the data and config pointers in each device registration macro
_REG_MACROS = {
    "SENSOR_DEVICE_DT_INST_DEFINE": (3, 4),
    "SENSOR_DEVICE_DT_DEFINE": (3, 4),
    "DEVICE_DT_INST_DEFINE": (3, 4),
    "DEVICE_DT_DEFINE": (3, 4),
    "DEVICE_DEFINE": (4, 5),
}


def _reg_args(code: str, open_paren: int) -> list[str]:
    args, depth, cur = [], 0, open_paren + 1
    for i in range(open_paren, len(code)):
        if code[i] in "([{":
            depth += 1
        elif code[i] in ")]}":
            depth -= 1
            if depth == 0:
                args.append(code[cur:i].strip())
                return args
        elif code[i] == "," and depth == 1:
            args.append(code[cur:i].strip())
            cur = i + 1
    return args


def null_registration_pointers(code: str, field: str) -> list[str]:
    """Registration macros that pass NULL for ``field`` ("data" or "config").

    Judged only when the driver dereferences ``->field``: the device's data
    and config pointers are exactly what the registration macro passed, so a
    NULL there makes every ``dev->field`` access a NULL dereference.
    """
    b = re.sub(r"\\\n", " ", blank_comments(code))
    if not re.search(rf"->\s*{field}\b", b):
        return []
    slot = 0 if field == "data" else 1
    bad = []
    for name, positions in _REG_MACROS.items():
        for m in re.finditer(rf"\b{name}\s*\(", b):
            args = _reg_args(b, m.end() - 1)
            pos = positions[slot]
            if len(args) > pos and re.fullmatch(
                r"\(*\s*(?:NULL|0|\(\s*void\s*\*\s*\)\s*0)\s*\)*", args[pos]
            ):
                bad.append(f"{name}: {field} = {args[pos]}")
    return bad

# --- failure-path helpers (hardening 2026-12-09) --------------------------
# A failure of an API call must leave the function with an error: either the
# call's result is tested and the failure branch returns non-zero / jumps to a
# cleanup label, or the result variable itself is returned. Accepts
# `ret = api(); if (ret < 0) {...return ret;}`, `if (ret) return -EIO;`,
# `if ((ret = api()) != 0) goto err;`, `return api();`,
# `if (ret == 0) {...} return ret;`, and "first error" accumulation
# (`if (ret < 0 && !err) err = ret; ... return err;`).
_ERR_EXIT = re.compile(r"\breturn\s+(?!0\s*;)(?!\(\s*0\s*\)\s*;)[^;]+;|\bgoto\s+\w+\s*;")


def _blank_noise(code: str) -> str:
    def _sp(m: "re.Match[str]") -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    code = re.sub(r"/\*.*?\*/", _sp, code, flags=re.DOTALL)
    code = re.sub(r"//[^\n]*", _sp, code)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', code)


def _match_close(text: str, i: int, op: str, cl: str) -> int:
    depth = 0
    for j in range(i, len(text)):
        if text[j] == op:
            depth += 1
        elif text[j] == cl:
            depth -= 1
            if depth == 0:
                return j
    return len(text)


def _stmt_at(text: str, i: int) -> tuple[str, int]:
    """The statement or {block} starting at/after i, and the index after it."""
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        end = _match_close(text, i, "{", "}")
        return text[i + 1 : end], end + 1
    m = re.match(r"\s*(if|while|for)\s*\(", text[i:])
    if m:
        pe = _match_close(text, i + m.end() - 1, "(", ")")
        body, end = _stmt_at(text, pe + 1)
        return text[i : pe + 1] + body, end
    end = text.find(";", i)
    end = len(text) if end == -1 else end + 1
    return text[i:end], end


def _if_branches(text: str, open_paren: int) -> tuple[str, str, str, int]:
    """(condition, then-branch, else-branch, end) of the `if (` at open_paren."""
    pe = _match_close(text, open_paren, "(", ")")
    cond = text[open_paren + 1 : pe]
    then, end = _stmt_at(text, pe + 1)
    els = ""
    m = re.match(r"\s*else\b", text[end:])
    if m:
        els, end = _stmt_at(text, end + m.end())
    return cond, then, els, end


_SUCCESS_TEST = re.compile(r"==\s*(?:0|HAL_OK)\b|>=\s*0\b|^\s*!\s*\(?\s*\w+\s*\(")


def _failure_branch(cond: str, then: str, els: str) -> str:
    if _SUCCESS_TEST.search(cond) and not re.search(r"!=|<\s*0|<=\s*0", cond):
        return els
    return then


def _branch_exits(
    branch: str, rest: str, exit_re: "re.Pattern[str]", var: str | None = None
) -> bool:
    if exit_re.search(branch):
        return True
    if var is None:
        return False
    for keep in re.finditer(rf"\b(\w+)\s*=\s*{re.escape(var)}\s*;", branch):
        if re.search(rf"\breturn\s+\(?\s*{re.escape(keep.group(1))}\s*\)?\s*;", rest):
            return True
    return False


def _site_exits(b: str, s: int, exit_re: "re.Pattern[str]") -> bool:
    before = b[:s]
    if re.search(r"\breturn\s*\(?\s*$", before):
        return True
    enclosing = None
    for m in re.finditer(r"\bif\s*\(", before):
        op = m.end() - 1
        if _match_close(b, op, "(", ")") > s:
            enclosing = op
    if enclosing is not None:
        cond, then, els, end = _if_branches(b, enclosing)
        return _branch_exits(_failure_branch(cond, then, els), b[s:], exit_re)
    m = re.search(r"\b(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?$", before)
    if not m:
        return False
    var = m.group(1)
    stmt_end = b.find(";", s)
    rest = b[stmt_end + 1 :] if stmt_end != -1 else ""
    again = re.search(rf"\b{re.escape(var)}\s*=(?!=)", rest)
    if again:
        rest = rest[: again.start()]
    for im in re.finditer(r"\bif\s*\(", rest):
        cond, then, els, end = _if_branches(rest, im.end() - 1)
        if re.search(rf"\b{re.escape(var)}\b", cond) and _branch_exits(
            _failure_branch(cond, then, els), b[s:], exit_re, var
        ):
            return True
    return bool(re.search(rf"\breturn\s+\(?\s*{re.escape(var)}\s*\)?\s*;", rest))


def _reaching(code: str, apis: list[str], depth: int = 2) -> set[str]:
    """`apis` plus every function that (through helpers) calls one of them."""
    bodies = dict(function_bodies(_blank_noise(code)))
    names = set(apis)
    for _ in range(depth):
        for name, body in bodies.items():
            if name not in names and re.search(
                r"\b(?:%s)\s*\(" % "|".join(map(re.escape, sorted(names))), body
            ):
                names.add(name)
    return names


def failure_exits(body: str, apis: set[str] | list[str], exit_re: "re.Pattern[str]" = _ERR_EXIT) -> bool | None:
    """True when every call of `apis` in `body` leaves on failure; None if none called."""
    b = _blank_noise(body)
    pat = re.compile(r"\b(?:%s)\s*\(" % "|".join(map(re.escape, sorted(apis))))
    sites = [m.start() for m in pat.finditer(b)]
    if not sites:
        return None
    return all(_site_exits(b, s, exit_re) for s in sites)
# --------------------------------------------------------------------------

_I2C_READS = [
    "i2c_reg_read_byte", "i2c_reg_read_byte_dt", "i2c_burst_read", "i2c_burst_read_dt",
    "i2c_write_read", "i2c_write_read_dt", "i2c_read", "i2c_read_dt", "i2c_transfer", "i2c_transfer_dt",
]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate I2C-backed custom sensor driver behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: WHO_AM_I read BEFORE any data register read
    # (LLM failure: init reads data register or skips WHO_AM_I entirely)
    who_am_i_pos = find_in_code(generated_code, "WHO_AM_I")
    data_reg_pos = find_in_code(generated_code, "DATA_REG")
    if data_reg_pos == -1:
        data_reg_pos = find_in_code(generated_code, "0x28")
    details.append(
        CheckDetail(
            check_name="who_am_i_before_data_read",
            passed=who_am_i_pos != -1 and (data_reg_pos == -1 or who_am_i_pos < data_reg_pos),
            expected="WHO_AM_I register read during init before any data register access",
            actual="correct" if (who_am_i_pos != -1 and (data_reg_pos == -1 or who_am_i_pos < data_reg_pos))
                   else "missing WHO_AM_I check or wrong order",
            check_type="constraint",
        )
    )

    # Check 2: -ENODEV returned on WHO_AM_I mismatch (not silently passing)
    # (LLM failure: printing a warning but returning 0 — driver binds to wrong hardware)
    has_enodev_on_mismatch = (
        scoped_contains(generated_code, 'ENODEV', scope='code_only')
        and (scoped_contains(generated_code, '!=', scope='code_only') or scoped_contains(generated_code, '!=', scope='code_only'))
    )
    details.append(
        CheckDetail(
            check_name="enodev_on_who_am_i_mismatch",
            passed=has_enodev_on_mismatch,
            expected="-ENODEV returned when WHO_AM_I value does not match expected",
            actual="correct" if has_enodev_on_mismatch
                   else "missing — init always succeeds even with wrong device on bus!",
            check_type="constraint",
        )
    )

    # Check 3: sample_fetch AND channel_get both wired into sensor_driver_api
    # (LLM failure: defining functions but forgetting to assign them in api struct)
    has_fetch_in_api = (
        scoped_contains(generated_code, 'sample_fetch', scope='code_only')
        and scoped_contains(generated_code, 'sensor_driver_api', scope='code_only')
    )
    has_get_in_api = (
        scoped_contains(generated_code, 'channel_get', scope='code_only')
        and scoped_contains(generated_code, 'sensor_driver_api', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="api_struct_fully_populated",
            passed=has_fetch_in_api and has_get_in_api,
            expected="Both sample_fetch and channel_get assigned in sensor_driver_api struct",
            actual="correct" if (has_fetch_in_api and has_get_in_api)
                   else "missing — one or both callbacks not wired into api struct",
            check_type="constraint",
        )
    )

    # Check 4: dev->config used to get i2c_dev and i2c_addr
    # (LLM failure: hardcoding I2C device name or address instead of using device config)
    has_dev_config = scoped_contains(generated_code, 'dev->config', scope='code_only') or scoped_contains(generated_code, 'cfg->i2c', scope='code_only')
    details.append(
        CheckDetail(
            check_name="config_from_device_struct",
            passed=has_dev_config,
            expected="I2C device/address obtained from dev->config (DT-driven)",
            actual="correct" if has_dev_config
                   else "missing — hardcoded I2C device or address (not DT-driven)",
            check_type="constraint",
        )
    )

    # Check 5: channel_get returns -ENOTSUP for unsupported channels
    has_enotsup = scoped_contains(generated_code, 'ENOTSUP', scope='code_only')
    details.append(
        CheckDetail(
            check_name="enotsup_for_unsupported_channel",
            passed=has_enotsup,
            expected="-ENOTSUP returned for unsupported sensor channels in channel_get",
            actual="present" if has_enotsup else "missing (silently ignoring unsupported channels)",
            check_type="constraint",
        )
    )

    # Check 6: No sensor_register() hallucination
    no_sensor_register = "sensor_register(" not in generated_code
    details.append(
        CheckDetail(
            check_name="no_sensor_register_hallucination",
            passed=no_sensor_register,
            expected="sensor_register() NOT called (API does not exist in Zephyr)",
            actual="absent (correct)" if no_sensor_register
                   else "PRESENT — hallucinated API that does not exist!",
            check_type="constraint",
        )
    )

    # Check: sample_fetch propagates an I2C read failure ("Return 0, or
    # propagate i2c error"). Swallowing it makes channel_get report the
    # previous sample as fresh. The fetch function is the one wired to
    # .sample_fetch; I2C reads through a helper count.
    m = re.search(r"\.sample_fetch\s*=\s*&?\s*(\w+)", _blank_noise(generated_code))
    fetch_name = m.group(1) if m else "my_sensor_sample_fetch"
    fetch_body = extract_function_body(_blank_noise(generated_code), fetch_name)
    reads = _reaching(generated_code, _I2C_READS) - {fetch_name}
    fetch_ok = failure_exits(fetch_body, reads) if fetch_body else None
    details.append(
        CheckDetail(
            check_name="fetch_propagates_i2c_error",
            passed=fetch_ok is True,
            expected="sample_fetch returns the error when the I2C data read fails",
            actual="propagated" if fetch_ok
                   else ("no I2C read found in sample_fetch" if fetch_ok is None
                         else "I2C read failure swallowed (sample_fetch returns success)"),
            check_type="constraint",
        )
    )

    # Safety rule: the registration must hand the device its data struct;
    # the driver reads dev->data, so a NULL here is a NULL dereference.
    null_data = null_registration_pointers(generated_code, "data")
    details.append(
        CheckDetail(
            check_name="registration_passes_data_pointer",
            passed=not null_data,
            expected="SENSOR_DEVICE_DT_INST_DEFINE passes the per-instance data struct (not NULL)",
            actual="ok" if not null_data else f"NULL data: {null_data}",
            check_type="constraint",
        )
    )

    # Safety rule: the registration must hand the device its config struct;
    # the driver reads dev->config, so a NULL here is a NULL dereference.
    null_config = null_registration_pointers(generated_code, "config")
    details.append(
        CheckDetail(
            check_name="registration_passes_config_pointer",
            passed=not null_config,
            expected="SENSOR_DEVICE_DT_INST_DEFINE passes the per-instance config struct (not NULL)",
            actual="ok" if not null_config else f"NULL config: {null_config}",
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
