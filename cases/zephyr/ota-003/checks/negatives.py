"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_UPGRADE = (
    "\tret = boot_request_upgrade(BOOT_UPGRADE_TEST);\n"
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"boot_request_upgrade failed: %d\\n\", ret);\n"
    "\t\tabort_update();\n"
    "\t\treturn ret;\n"
    "\t}\n\n"
)
_LOOP_START = "\tfor (i = 0; i < NUM_CHUNKS; i++) {\n"
_INIT_CHECK = (
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"flash_img_init failed: %d\\n\", ret);\n"
    "\t\treturn ret;\n"
    "\t}\n"
)
_WRITE_FAIL = (
    "\t\tif (ret < 0) {\n"
    "\t\t\tprintk(\"flash_img_buffered_write failed at chunk %d: %d\\n\", i + 1, ret);\n"
    "\t\t\tabort_update();\n"
    "\t\t\treturn ret;\n"
    "\t\t}\n"
)

NEGATIVES = [
    {
        "name": "upgrade_omitted",
        "description": "the image is written but never marked for a test boot",
        "mutation": lambda code: code.replace(_UPGRADE, ""),
        "must_fail": ["upgrade_after_writes"],
    },
    {
        "name": "upgrade_before_writes",
        "description": "boot_request_upgrade() runs before the write loop",
        "mutation": lambda code: code.replace(_UPGRADE, "").replace(
            _LOOP_START, _UPGRADE + _LOOP_START
        ),
        "must_fail": ["upgrade_after_writes"],
    },
    {
        "name": "never_flushed",
        "description": "every chunk is written with flush = false; the buffered tail never reaches flash",
        "mutation": lambda code: code.replace(
            "flash_img_buffered_write(&ctx, chunk, sizeof(chunk), last);",
            "flash_img_buffered_write(&ctx, chunk, sizeof(chunk), false);",
        ),
        "must_fail": ["last_chunk_flushed"],
    },
    {
        "name": "flush_every_chunk",
        "description": "every chunk in the loop is flushed instead of only the last",
        "mutation": lambda code: code.replace(
            "flash_img_buffered_write(&ctx, chunk, sizeof(chunk), last);",
            "flash_img_buffered_write(&ctx, chunk, sizeof(chunk), true);",
        ),
        "must_fail": ["flush_only_last"],
    },
    {
        "name": "permanent_upgrade",
        "description": "a permanent swap is requested, so MCUboot can never revert the image",
        "mutation": lambda code: code.replace("BOOT_UPGRADE_TEST", "BOOT_UPGRADE_PERMANENT"),
        "must_fail": ["upgrade_requested_as_test"],
    },
    {
        "name": "write_failure_not_aborted",
        "description": "a failed write returns without erasing the partly written slot",
        "mutation": lambda code: code.replace(
            "\t\t\tabort_update();\n\t\t\treturn ret;", "\t\t\treturn ret;"
        ),
        "must_fail": ["write_failure_aborts"],
    },
    {
        "name": "upgrade_failure_not_aborted",
        "description": "a failed boot_request_upgrade() returns without erasing the slot",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"boot_request_upgrade failed: %d\\n\", ret);\n\t\tabort_update();\n",
            "\t\tprintk(\"boot_request_upgrade failed: %d\\n\", ret);\n",
        ),
        "must_fail": ["upgrade_failure_aborts"],
    },
    {
        "name": "write_failure_continues",
        "description": "a failed write erases the slot but the loop goes on and the upgrade is still requested",
        "mutation": lambda code: code.replace(
            "\t\t\tabort_update();\n\t\t\treturn ret;", "\t\t\tabort_update();"
        ),
        "must_fail": ["write_error_handling"],
    },
    {
        "name": "write_result_unchecked",
        "description": "the flash_img_buffered_write() result is never tested",
        "mutation": lambda code: code.replace(_WRITE_FAIL, "", 1),
        "must_fail": ["write_error_handling"],
    },
    {
        "name": "init_result_unchecked",
        "description": "flash_img_init() failure ignored; chunks are written through an unopened context",
        "mutation": lambda code: code.replace(_INIT_CHECK, "", 1),
        "must_fail": ["init_result_checked"],
    },
    {
        "name": "upgrade_result_unchecked",
        "description": "boot_request_upgrade() failure ignored; the device reboots claiming success",
        "mutation": lambda code: code.replace(
            _UPGRADE, "\t(void)boot_request_upgrade(BOOT_UPGRADE_TEST);\n\n", 1
        ),
        "must_fail": ["upgrade_result_checked"],
    },
    {
        "name": "reboot_before_upgrade",
        "description": "the device reboots before the image is marked",
        "mutation": lambda code: code.replace(_UPGRADE, "\tsys_reboot(SYS_REBOOT_COLD);\n" + _UPGRADE),
        "must_fail": ["reboot_after_upgrade"],
    },
]
