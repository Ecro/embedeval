"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

* redownload_from_idle : IDLE immediately starts a new download. After a
  failed self-test the unconfirmed image returns to IDLE and the download
  overwrites the slot MCUboot would roll back to.
* reconfirm_from_idle : IDLE sends an unconfirmed image back to CONFIRMING,
  restarting the 30 s window, so a late self-test pass still confirms.
"""

_IDLE = "\t\tcase OTA_IDLE:\n\t\t\tk_sleep(K_FOREVER);\n\t\t\tbreak;\n"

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
        "name": "reconfirm_from_idle",
        "description": "an unconfirmed image goes IDLE -> CONFIRMING again with a fresh deadline",
        "mutation": lambda code: code.replace(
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
    # 2026-12 safety-rule hardening: one seeded violation per closed hole.
    {
        "name": "confirm_on_self_test_fail",
        "description": 'self-test failure only logged, confirmation proceeds',
        "mutation": lambda code: code.replace('\t\tprintk("Self-test failed (%d) — not confirming, rollback will occur\\n", ret);\n\t\treturn ret;', '\t\tprintk("Self-test failed (%d) — not confirming, rollback will occur\\n", ret);', 1),
        "must_fail": ["self_test_result_gates_confirm"],
    },
    {
        "name": "confirm_before_self_test",
        "description": 'confirmation done before self-test',
        "mutation": lambda code: code.replace('\tret = self_test();\n\tif (ret != 0) {\n\t\tprintk("Self-test failed (%d) — not confirming, rollback will occur\\n", ret);\n\t\treturn ret;\n\t}\n', '', 1).replace('\tprintk("Image confirmed successfully\\n");\n\t*state = OTA_IDLE;', '\tret = self_test();\n\tif (ret != 0) {\n\t\tprintk("Self-test failed (%d) — not confirming, rollback will occur\\n", ret);\n\t\treturn ret;\n\t}\n\tprintk("Image confirmed successfully\\n");\n\t*state = OTA_IDLE;', 1),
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
        "description": 'done(true) failure ignored, still reboots',
        "mutation": lambda code: code.replace('\tret = dfu_target_done(true);\n\tif (ret < 0) {\n\t\tprintk("dfu_target_done failed: %d\\n", ret);\n\t\tdfu_target_done(false);\n\t\treturn ret;\n\t}\n', '\t(void)dfu_target_done(true);\n', 1),
        "must_fail": ["verify_result_gates_reboot"],
    },
    {
        "name": "no_timeout",
        "description": 'deadline check removed',
        "mutation": lambda code: code.replace('\tif (k_uptime_get() > deadline) {\n\t\tprintk("Confirm timeout — not confirming, rollback will occur\\n");\n\t\treturn -ETIMEDOUT;\n\t}\n', '\t(void)deadline;\n', 1),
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
        "description": 'write failure does not abort the DFU target',
        "mutation": lambda code: code.replace('\t\t\tdfu_target_done(false);\n\t\t\treturn ret;', '\t\t\treturn ret;', 1),
        "must_fail": ["write_failure_aborts_dfu"],
    },
]
