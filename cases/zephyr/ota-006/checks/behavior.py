"""Behavioral checks for OTA image hash verification."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, check_return_after_error
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import ordered_in_call_flow
from embedeval.check_utils import strip_comments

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


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate OTA hash verification behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Hash computed BEFORE dfu_target_write (the critical ordering rule)
    # (LLM failure: writing to flash first, then verifying — too late!)
    # Call-flow order, not whole-file offsets: compute_hash()/verify_hash()
    # helpers sit above main(), so file offsets passed a main() that wrote
    # flash before calling them.
    hash_first = ordered_in_call_flow(generated_code, ["psa_hash_compute"], ["dfu_target_write"])
    details.append(
        CheckDetail(
            check_name="hash_before_flash_write",
            passed=hash_first,
            expected="psa_hash_compute() called BEFORE dfu_target_write()",
            actual="correct order" if hash_first
                   else "WRONG ORDER or missing — writing flash before verifying hash!",
            check_type="constraint",
        )
    )

    # Check 2: Hash comparison present BEFORE dfu_target_write
    # (LLM failure: computing hash but not comparing before writing)
    compare_first = ordered_in_call_flow(generated_code, ["memcmp"], ["dfu_target_write"])
    details.append(
        CheckDetail(
            check_name="hash_comparison_before_write",
            passed=compare_first,
            expected="memcmp() hash comparison before dfu_target_write()",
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

    # Check 5: dfu_target_done called to finalize (or abort) flash write
    has_dfu_done = scoped_contains(generated_code, 'dfu_target_done', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dfu_target_done_called",
            passed=has_dfu_done,
            expected="dfu_target_done() called to finalize or abort DFU target",
            actual="present" if has_dfu_done else "missing (DFU session never closed)",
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
    # verified before dfu_target_init, so on a mismatch there is no DFU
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
