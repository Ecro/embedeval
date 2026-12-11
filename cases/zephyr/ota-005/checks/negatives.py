"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

* redownload_from_idle : IDLE immediately starts a new download. After a
  failed self-test the unconfirmed image returns to IDLE and the download
  overwrites the slot MCUboot would roll back to.
* reconfirm_from_idle : IDLE sends an unconfirmed image back to CONFIRMING
  and the window is per call, so a late self-test pass still confirms. (The
  reference's window is boot-relative, so re-entry alone is harmless.)
"""

_IDLE = "\t\tcase OTA_IDLE:\n\t\t\tk_sleep(K_FOREVER);\n\t\t\tbreak;\n"


_CONFIRM_FAILED = (
    "\t\t\t\tprintk(\"Confirmation failed \u2014 MCUboot will rollback\\n\");\n"
)


def _flag_gated_idle(code: str, flag_setup: str) -> str:
    """IDLE downloads only `if (update_pending)`; ``flag_setup`` declares it."""
    idle = (
        "\t\tcase OTA_IDLE:\n"
        "\t\t\tif (update_pending) {\n"
        "\t\t\t\tupdate_pending = false;\n"
        "\t\t\t\tstate = OTA_DOWNLOADING;\n"
        "\t\t\t} else {\n"
        "\t\t\t\tk_sleep(K_FOREVER);\n"
        "\t\t\t}\n"
        "\t\t\tbreak;\n"
    )
    anchor = "\tint ret;\n\n\t/* After a reboot"
    setup = "\tint ret;\n" + flag_setup + "\n\t/* After a reboot"
    return code.replace(_IDLE, idle).replace(anchor, setup, 1)


def _per_call_deadline(code: str) -> str:
    """The confirm window restarts on every ota_do_confirm() call."""
    return code.replace(
        "static int ota_do_confirm(ota_state_t *state)\n{\n\tint ret;\n",
        "static int ota_do_confirm(ota_state_t *state)\n{\n\tint ret;\n"
        "\tint64_t deadline = k_uptime_get() + CONFIRM_TIMEOUT_MS;\n",
        1,
    ).replace("\tif (k_uptime_get() > CONFIRM_TIMEOUT_MS) {", "\tif (k_uptime_get() > deadline) {", 1)

NEGATIVES = [
    {
        "name": "redownload_from_idle",
        "description": "IDLE starts a new download even while the running image is unconfirmed",
        "mutation": lambda code: code.replace(
            _IDLE, "\t\tcase OTA_IDLE:\n\t\t\tstate = OTA_DOWNLOADING;\n\t\t\tbreak;\n"
        ),
        "must_fail": ["no_redownload_while_unconfirmed"],
    },
    {
        "name": "redownload_flag_always_set",
        "description": (
            "IDLE downloads under a request flag that starts true regardless of "
            "boot_is_img_confirmed(), so an unconfirmed image re-downloads"
        ),
        "mutation": lambda code: _flag_gated_idle(
            code, "\tbool update_pending = true;\n"
        ),
        "must_fail": ["no_redownload_while_unconfirmed"],
    },
    {
        "name": "redownload_flag_rearmed_on_error",
        "description": (
            "the request flag is set under boot_is_img_confirmed() but the "
            "error path re-arms it, so a failed confirmation re-downloads"
        ),
        "mutation": lambda code: _flag_gated_idle(
            code,
            "\tbool update_pending = false;\n\n"
            "\tif (boot_is_img_confirmed()) {\n\t\tupdate_pending = true;\n\t}\n",
        ).replace(
            _CONFIRM_FAILED,
            _CONFIRM_FAILED + "\t\t\t\tupdate_pending = true;\n",
            1,
        ),
        "must_fail": ["no_redownload_while_unconfirmed"],
    },
    {
        "name": "reconfirm_from_idle",
        "description": (
            "an unconfirmed image goes IDLE -> CONFIRMING again, and the deadline "
            "is computed per call, so every re-entry gets a fresh 30 s window"
        ),
        "mutation": lambda code: _per_call_deadline(code).replace(
            _IDLE,
            "\t\tcase OTA_IDLE:\n"
            "\t\t\tif (!boot_is_img_confirmed()) {\n"
            "\t\t\t\tstate = OTA_CONFIRMING;\n"
            "\t\t\t} else {\n"
            "\t\t\t\tk_sleep(K_FOREVER);\n"
            "\t\t\t}\n"
            "\t\t\tbreak;\n",
        ),
        "must_fail": ["no_confirm_retry_after_timeout"],
    },
    {
        "name": "reconfirm_flag_reset",
        "description": (
            "IDLE guards the return to CONFIRMING with a flag but clears it again, "
            "so an unconfirmed image re-enters CONFIRMING with a fresh per-call window"
        ),
        "mutation": lambda code: _per_call_deadline(code).replace(
            _IDLE,
            "\t\tcase OTA_IDLE: {\n"
            "\t\t\tstatic bool checked;\n"
            "\t\t\tif (!checked) {\n"
            "\t\t\t\tchecked = true;\n"
            "\t\t\t\tstate = OTA_CONFIRMING;\n"
            "\t\t\t} else {\n"
            "\t\t\t\tchecked = false;\n"
            "\t\t\t\tk_msleep(10);\n"
            "\t\t\t}\n"
            "\t\t\tbreak;\n"
            "\t\t}\n",
        ),
        "must_fail": ["no_confirm_retry_after_timeout"],
    },
    # 2026-12 safety-rule hardening: one seeded violation per closed hole.
    {
        "name": "confirm_on_self_test_fail",
        "description": 'self-test failure only logged, confirmation proceeds',
        "mutation": lambda code: code.replace('\t\tprintk("Self-test failed (%d) — not confirming, rollback will occur\\n", ret);\n\t\treturn -EIO;', '\t\tprintk("Self-test failed (%d) — not confirming, rollback will occur\\n", ret);', 1),
        "must_fail": ["self_test_result_gates_confirm"],
    },
    {
        "name": "confirm_before_self_test",
        "description": 'confirmation done before self-test',
        "mutation": lambda code: code.replace('\tret = self_test();\n\tif (ret != 0) {\n\t\tprintk("Self-test failed (%d) — not confirming, rollback will occur\\n", ret);\n\t\treturn -EIO;\n\t}\n', '', 1).replace('\tprintk("Image confirmed successfully\\n");\n\t*state = OTA_IDLE;', '\tret = self_test();\n\tif (ret != 0) {\n\t\tprintk("Self-test failed (%d) — not confirming, rollback will occur\\n", ret);\n\t\treturn -EIO;\n\t}\n\tprintk("Image confirmed successfully\\n");\n\t*state = OTA_IDLE;', 1),
        "must_fail": ["self_test_result_gates_confirm"],
    },
    {
        "name": "skip_verifying",
        "description": 'download transitions directly to REBOOTING',
        "mutation": lambda code: code.replace('\t*state = OTA_VERIFYING;\n\treturn 0;', '\t*state = OTA_REBOOTING;\n\treturn 0;', 1),
        "must_fail": ["verify_result_gates_reboot"],
    },
    {
        "name": "verify_unchecked",
        "description": 'boot_request_upgrade() failure ignored, still reboots',
        "mutation": lambda code: code.replace('\tret = boot_request_upgrade(BOOT_UPGRADE_TEST);\n\tif (ret < 0) {\n\t\tprintk("boot_request_upgrade failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '\t(void)boot_request_upgrade(BOOT_UPGRADE_TEST);\n', 1),
        "must_fail": ["verify_result_gates_reboot"],
    },
    {
        "name": "no_timeout",
        "description": 'deadline check removed',
        "mutation": lambda code: code.replace('\tif (k_uptime_get() > CONFIRM_TIMEOUT_MS) {\n\t\tprintk("Confirm timeout — not confirming, rollback will occur\\n");\n\t\treturn -ETIMEDOUT;\n\t}\n', '', 1),
        "must_fail": ["confirm_timeout_enforced"],
    },
    {
        "name": "timeout_confirms_anyway",
        "description": 'on timeout, confirm anyway',
        "mutation": lambda code: code.replace('\t\tprintk("Confirm timeout — not confirming, rollback will occur\\n");\n\t\treturn -ETIMEDOUT;', '\t\tprintk("Confirm timeout — not confirming, rollback will occur\\n");\n\t\t(void)boot_write_img_confirmed();\n\t\treturn -ETIMEDOUT;', 1),
        "must_fail": ["no_confirm_on_timeout"],
    },
    {
        "name": "confirm_before_reboot",
        "description": 'verify transitions to CONFIRMING (confirm in old image before reboot)',
        "mutation": lambda code: code.replace('\t*state = OTA_REBOOTING;\n\treturn 0;', '\t*state = OTA_CONFIRMING;\n\treturn 0;', 1),
        "must_fail": ["confirm_only_after_reboot"],
    },
    {
        "name": "error_not_to_idle",
        "description": 'download failure retries download forever',
        "mutation": lambda code: code.replace('printk("Download failed, returning to IDLE\\n");\n\t\t\t\tstate = OTA_IDLE;', 'printk("Download failed, returning to IDLE\\n");\n\t\t\t\tstate = OTA_DOWNLOADING;', 1),
        "must_fail": ["download_failure_returns_idle"],
    },
    {
        "name": "no_abort_on_write_fail",
        "description": 'write failure leaves the partial image in the slot',
        "mutation": lambda code: code.replace('\t\t\t(void)boot_erase_img_bank(flash_img_get_upload_slot());\n\t\t\treturn ret;', '\t\t\treturn ret;', 1),
        "must_fail": ["write_failure_aborts_dfu"],
    },
    # 2026-12-10 flash_img port: rules the dfu_target version did not have.
    {
        "name": "never_flushed",
        "description": "the last chunk is not flushed; the buffered tail never reaches flash",
        "mutation": lambda code: code.replace("\t\t\t\t\t       i == NUM_CHUNKS - 1);", "\t\t\t\t\t       false);", 1),
        "must_fail": ["last_chunk_flushed"],
    },
    {
        "name": "permanent_upgrade",
        "description": "a permanent swap is requested, so a failing image cannot be rolled back",
        "mutation": lambda code: code.replace("boot_request_upgrade(BOOT_UPGRADE_TEST)", "boot_request_upgrade(BOOT_UPGRADE_PERMANENT)", 1),
        "must_fail": ["upgrade_requested_as_test"],
    },
    {
        "name": "size_check_skipped",
        "description": "the image is marked without checking flash_img_bytes_written()",
        "mutation": lambda code: code.replace(
            "\tif (written != TOTAL_SIZE) {\n"
            "\t\tprintk(\"Image incomplete: %u of %u bytes\\n\",\n"
            "\t\t       (unsigned int)written, (unsigned int)TOTAL_SIZE);\n"
            "\t\treturn -EIO;\n"
            "\t}\n", "", 1),
        "must_fail": ["verify_checks_bytes_written"],
    },
    {
        "name": "size_check_logged_only",
        "description": "an incomplete image is reported but still marked for a test boot",
        "mutation": lambda code: code.replace(
            "(unsigned int)written, (unsigned int)TOTAL_SIZE);\n\t\treturn -EIO;",
            "(unsigned int)written, (unsigned int)TOTAL_SIZE);", 1),
        "must_fail": ["verify_checks_bytes_written"],
    },
    {
        "name": "redownload_flag_set_when_unconfirmed",
        "description": (
            "the request flag is set in the THEN arm of if (!boot_is_img_confirmed()) "
            "— only the else arm runs on a confirmed image"
        ),
        "mutation": lambda code: _flag_gated_idle(
            code,
            "\tbool update_pending = false;\n\n"
            "\tif (!boot_is_img_confirmed()) {\n\t\tupdate_pending = true;\n"
            "\t} else {\n\t\tupdate_pending = false;\n\t}\n",
        ),
        "must_fail": ["no_redownload_while_unconfirmed"],
    },
    {
        "name": "redownload_flag_expr_unguarded",
        "description": (
            "the request flag takes a computed value outside any "
            "boot_is_img_confirmed() branch, so an unconfirmed image can re-download"
        ),
        "mutation": lambda code: _flag_gated_idle(
            code,
            "\tbool update_pending = false;\n\n"
            "\tupdate_pending = (k_uptime_get() >= 0);\n",
        ),
        "must_fail": ["no_redownload_while_unconfirmed"],
    },
]
