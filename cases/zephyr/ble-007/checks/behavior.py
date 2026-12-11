"""Behavioral checks for BLE advertising with manufacturer data."""

import re

from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.models import CheckDetail
from embedeval.check_utils import blank_comments
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import find_in_code

_BLE_HALLUCINATED_APIS = [
    "BLEDevice.connect",
    "BLEDevice.init",
    "gap_connect(",
    "ble_gap_connect(",
    "esp_ble_gap_",
    "esp_bt_",
    "nimble_port_",
]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate manufacturer data structure validity and size constraints."""
    details: list[CheckDetail] = []

    # Check 1: No cross-platform BLE API hallucinations
    cross_platform_hits = check_no_cross_platform_apis(
        generated_code, skip_platforms=["POSIX", "Linux_Userspace"]
    )
    ble_hallucinations = [
        api for api in _BLE_HALLUCINATED_APIS if api in generated_code
    ]
    no_wrong_apis = not cross_platform_hits and not ble_hallucinations
    details.append(
        CheckDetail(
            check_name="no_cross_platform_ble_apis",
            passed=no_wrong_apis,
            expected="Only Zephyr BLE APIs; no Arduino/NimBLE/ESP-IDF APIs",
            actual=(
                "clean"
                if no_wrong_apis
                else f"found: {[x[0] for x in cross_platform_hits] + ble_hallucinations}"
            ),
            check_type="hallucination",
        )
    )

    # Check 2: bt_enable before bt_le_adv_start (ordering)
    enable_pos = find_in_code(generated_code, "bt_enable")
    adv_pos = find_in_code(generated_code, "bt_le_adv_start")
    enable_before_adv = (
        enable_pos != -1 and adv_pos != -1 and enable_pos < adv_pos
    )
    details.append(
        CheckDetail(
            check_name="bt_enable_before_adv",
            passed=enable_before_adv,
            expected="bt_enable() called before bt_le_adv_start()",
            actual="correct" if enable_before_adv else "wrong order",
            check_type="constraint",
        )
    )

    # Check 3: Company ID is present (at least 2 bytes as per BT spec)
    has_two_byte_company_id = (
        scoped_contains(generated_code, '0x59, 0x00', scope='code_only')
        or scoped_contains(generated_code, '0x59,0x00', scope='code_only')
        or scoped_contains(generated_code, 'COMPANY_ID', scope='code_only')
        or bool(re.search(r"BT_DATA_MANUFACTURER_DATA.*0x[0-9a-fA-F]{2}.*0x[0-9a-fA-F]{2}", generated_code))
    )
    details.append(
        CheckDetail(
            check_name="company_id_two_bytes",
            passed=bool(has_two_byte_company_id),
            expected="Company ID present as 2 bytes (little-endian) in manufacturer data",
            actual="present" if has_two_byte_company_id else "missing — BT spec requires 2-byte company ID",
            check_type="constraint",
        )
    )

    # Check 4: Advertising data has FLAGS entry
    has_flags = scoped_contains(generated_code, 'BT_DATA_FLAGS', scope='code_only')
    details.append(
        CheckDetail(
            check_name="ad_flags_present",
            passed=has_flags,
            expected="BT_DATA_FLAGS present in advertising data",
            actual="present" if has_flags else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: BT_DATA_MANUFACTURER_DATA type used (hallucination: using wrong type constant)
    has_mfr_data = scoped_contains(generated_code, 'BT_DATA_MANUFACTURER_DATA', scope='code_only')
    details.append(
        CheckDetail(
            check_name="manufacturer_data_type_correct",
            passed=has_mfr_data,
            expected="BT_DATA_MANUFACTURER_DATA used for manufacturer data AD type",
            actual="present" if has_mfr_data else "missing — wrong or omitted AD type",
            check_type="exact_match",
        )
    )

    # Check 6: bt_enable() and bt_le_adv_start() results each tested (prompt
    # reqs 6 and 8); any `if (err)` in the file used to pass.
    has_err_check = _result_checked(generated_code, "bt_enable") and _results_checked(
        generated_code, ["bt_le_adv_start", "bt_le_ext_adv_start"]
    )
    details.append(
        CheckDetail(
            check_name="error_handling",
            passed=has_err_check,
            expected="bt_enable() and bt_le_adv_start() return values tested",
            actual="present" if has_err_check else "missing",
            check_type="constraint",
        )
    )

    # Check 7: the AD count passed to bt_le_adv_start() matches the array. The
    # prompt does not ask for ARRAY_SIZE, so sizeof(ad)/sizeof(ad[0]) or a
    # literal equal to the entry count are as good; a wrong count is not.
    has_array_size = _adv_count_matches(generated_code)
    details.append(
        CheckDetail(
            check_name="array_size_used",
            passed=has_array_size,
            expected="bt_le_adv_start() AD count derived from (or equal to) the ad[] length",
            actual="present" if has_array_size else "count does not match the ad[] array",
            check_type="exact_match",
        )
    )

    # Check 8: Total AD payload does not exceed 31 bytes
    # Hallucination: LLMs sometimes generate enormous manufacturer data payloads
    # We detect if the manufacturer data macro has > 25 hex bytes inside
    mfr_match = re.search(
        r"BT_DATA_BYTES\s*\(\s*BT_DATA_MANUFACTURER_DATA\s*,([^)]+)\)",
        generated_code,
        re.DOTALL,
    )
    if mfr_match:
        payload_str = mfr_match.group(1)
        hex_bytes = re.findall(r"0x[0-9a-fA-F]{2}", payload_str)
        # AD structure overhead: 1 byte length + 1 byte type; max data = 29 bytes
        payload_fits = len(hex_bytes) <= 29
    else:
        payload_fits = True  # If no match, cannot determine, pass
    details.append(
        CheckDetail(
            check_name="manufacturer_payload_fits_ad",
            passed=payload_fits,
            expected="Manufacturer data payload fits in 29 bytes (31 - 2 overhead)",
            actual=(
                "fits"
                if payload_fits
                else f"too large — {len(hex_bytes) if mfr_match else '?'} bytes exceeds 29"
            ),
            check_type="constraint",
        )
    )

    return details


def _blank_noise(code: str) -> str:
    """Blank comments and string-literal contents, keeping every offset."""
    code = blank_comments(code)
    return re.sub(
        r'"(?:[^"\\\n]|\\.)*"', lambda m: re.sub(r"[^\n]", " ", m.group(0)), code
    )


def _in_test(prefix: str) -> bool:
    """True when the statement text before a call puts it in a test.

    Inside the parentheses of if/while/switch, after ``return``, or as an
    operand of ``?:``/``&&``/``||``/assert.
    """
    if re.search(r"\breturn\b|\?|&&|\|\||\b(?:__ASSERT\w*|assert)\s*\(", prefix):
        return True
    for kw in re.finditer(r"\b(?:if|while|switch)\s*\(", prefix):
        tail = prefix[kw.end() - 1 :]
        if tail.count("(") > tail.count(")"):
            return True
    return False


def _stmt_prefix(src: str, pos: int) -> str:
    """Text of the current statement before ``pos``."""
    start = max(src.rfind(";", 0, pos), src.rfind("{", 0, pos), src.rfind("}", 0, pos))
    return src[start + 1 : pos]


def _result_checked(code: str, api: str) -> bool:
    """True when every call of ``api`` has its return value tested or returned.

    Accepts ``if (api(...))``, ``if ((err = api(...)) < 0)``, ``return api(...)``
    and ``x = api(...);`` whose next read of ``x`` is a test (if/while/switch/
    return/?:/assert). A bare call, a ``(void)`` cast, or a result variable that
    is overwritten before being tested is unchecked.
    """
    src = _blank_noise(code)
    sites = list(re.finditer(rf"\b{re.escape(api)}\s*\(", src))
    if not sites:
        return False
    for site in sites:
        prefix = _stmt_prefix(src, site.start())
        if _in_test(prefix):
            continue
        assign = re.search(r"(\w+)\s*=\s*(?:\(\s*\w+\s*\)\s*)?$", prefix)
        if not assign:
            return False
        var = assign.group(1)
        end = src.find(";", site.end())
        if end == -1:
            return False
        use = re.search(rf"\b{re.escape(var)}\b", src[end:])
        if not use:
            return False
        upos = end + use.start()
        if re.match(rf"{re.escape(var)}\s*=(?!=)", src[upos:]):
            return False
        if not _in_test(_stmt_prefix(src, upos)):
            return False
    return True


def _results_checked(code: str, apis: list[str]) -> bool:
    """At least one of ``apis`` is called, and every call of each is tested."""
    called = [a for a in apis if re.search(rf"\b{a}\s*\(", _blank_noise(code))]
    return bool(called) and all(_result_checked(code, a) for a in called)


def _split_top(text: str) -> list[str]:
    """Split ``text`` on commas that are not nested in (), [] or {}."""
    parts, depth, cur = [], 0, ""
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts]


def _adv_count_matches(code: str) -> bool:
    """Every bt_le_adv_start()'s AD count is ARRAY_SIZE(arr), the
    sizeof(arr)/sizeof(arr[0]) idiom, or a constant equal to arr's entry count."""
    src = _blank_noise(code)
    calls = list(re.finditer(r"\bbt_le_adv_start\s*\(", src))
    if not calls:
        return False
    for call in calls:
        depth, end = 1, call.end()
        while end < len(src) and depth:
            depth += {"(": 1, ")": -1}.get(src[end], 0)
            end += 1
        args = _split_top(src[call.end() : end - 1])
        if len(args) < 3:
            return False
        arr, count = args[1].lstrip("&").strip(), re.sub(r"\s+", "", args[2])
        a = re.escape(arr)
        if re.fullmatch(
            rf"ARRAY_SIZE\({a}\)|\(?sizeof\(?{a}\)?/sizeof\(?(?:{a}\[0\]|\*{a})\)?\)?",
            count,
        ):
            continue
        init = re.search(rf"\b{a}\s*\[[^\]]*\]\s*=\s*\{{", src)
        if not init:
            return False
        close = _brace_end(src, init.end() - 1)
        entries = [e for e in _split_top(src[init.end() : close]) if e]
        value = count if count.isdigit() else None
        if value is None:
            m = re.search(rf"#define\s+{re.escape(count)}\s+\(?(\d+)", src)
            value = m.group(1) if m else None
        if value is None or int(value) != len(entries):
            return False
    return True


def _brace_end(src: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(src)
