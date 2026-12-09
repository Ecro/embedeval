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
]
