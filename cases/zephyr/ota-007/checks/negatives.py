"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_UPGRADE = (
    "\tret = boot_request_upgrade(BOOT_UPGRADE_TEST);\n"
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"boot_request_upgrade failed: %d\\n\", ret);\n"
    "\t\treturn ret;\n"
    "\t}\n\n"
)
_LOOP = "\tfor (size_t i = 0; i < num_chunks; i++) {\n"
_ERASE = "\t\t\t(void)boot_erase_img_bank(flash_img_get_upload_slot());\n"
_WRITE_FAIL = (
    "\t\tif (ret < 0) {\n"
    "\t\t\tprintk(\"flash_img_buffered_write failed at chunk %zu: %d\\n\", i + 1, ret);\n"
    + _ERASE
    + "\t\t\treturn ret;\n"
    "\t\t}\n"
)
_INIT_CHECK = (
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"flash_img_init failed: %d\\n\", ret);\n"
    "\t\treturn ret;\n"
    "\t}\n"
)

NEGATIVES = [
    # 2026-12 safety-rule hardening: one seeded violation per closed hole.
    {
        "name": "uint16_bytes_received",
        "description": 'uint16_t counter (wraps at 65536 -> 0%)',
        "mutation": lambda code: code.replace('size_t bytes_received = 0;', 'uint16_t bytes_received = 0;', 1),
        "must_fail": ["received_counter_not_narrow"],
    },
    {
        "name": "upgrade_omitted",
        "description": "the image is written but never marked for a test boot",
        "mutation": lambda code: code.replace(_UPGRADE, "", 1),
        "must_fail": ["upgrade_after_loop"],
    },
    {
        "name": "upgrade_before_loop",
        "description": "the image is marked for a test boot before it is written",
        "mutation": lambda code: code.replace(_UPGRADE, "", 1).replace(_LOOP, _UPGRADE + _LOOP, 1),
        "must_fail": ["upgrade_after_loop"],
    },
    # 2026-12-10 flash_img port (replaces dfu_target_done(false) / init size).
    {
        "name": "write_failure_not_aborted",
        "description": "a failed chunk write returns without erasing the partly written slot",
        "mutation": lambda code: code.replace(_ERASE, "", 1),
        "must_fail": ["abort_on_write_error"],
    },
    {
        "name": "write_failure_continues",
        "description": "a failed write erases the slot but the loop goes on and the upgrade is requested",
        "mutation": lambda code: code.replace(_ERASE + "\t\t\treturn ret;\n", _ERASE, 1),
        "must_fail": ["write_error_checked_in_loop"],
    },
    {
        "name": "write_result_unchecked",
        "description": "flash_img_buffered_write() results are never tested",
        "mutation": lambda code: code.replace(_WRITE_FAIL, "", 1),
        "must_fail": ["write_error_checked_in_loop", "abort_on_write_error"],
    },
    {
        "name": "never_flushed",
        "description": "no chunk is flushed; the buffered tail never reaches flash",
        "mutation": lambda code: code.replace(
            "flash_img_buffered_write(&ctx, chunk, CHUNK_SIZE, last);",
            "flash_img_buffered_write(&ctx, chunk, CHUNK_SIZE, false);",
            1,
        ),
        "must_fail": ["last_chunk_flushed"],
    },
    {
        "name": "permanent_upgrade",
        "description": "a permanent swap is requested, so a bad image can never be reverted",
        "mutation": lambda code: code.replace("BOOT_UPGRADE_TEST", "BOOT_UPGRADE_PERMANENT", 1),
        "must_fail": ["upgrade_requested_as_test"],
    },
    {
        "name": "init_unchecked",
        "description": "flash_img_init() failure ignored",
        "mutation": lambda code: code.replace(_INIT_CHECK, "", 1),
        "must_fail": ["init_and_upgrade_results_checked"],
    },
    {
        "name": "upgrade_unchecked",
        "description": "boot_request_upgrade() failure ignored; success reported anyway",
        "mutation": lambda code: code.replace(
            _UPGRADE, "\t(void)boot_request_upgrade(BOOT_UPGRADE_TEST);\n\n", 1
        ),
        "must_fail": ["init_and_upgrade_results_checked"],
    },
]
