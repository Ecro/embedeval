"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_VERIFY = (
    "\t/* Step 2: Read back and verify */\n"
    "\tret = nvs_read(&nvs, CONFIG_ID_TEMP, &verify_buf, sizeof(verify_buf));\n"
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"nvs_read verify failed: %d\\n\", (int)ret);\n"
    "\t\treturn (int)ret;\n"
    "\t}\n\n"
    "\tif (memcmp(new_cfg, &verify_buf, sizeof(*new_cfg)) != 0) {\n"
    "\t\tprintk(\"CONFIG COMMIT FAILED: verify mismatch\\n\");\n"
    "\t\treturn -EIO;\n"
    "\t}\n\n"
)
_COMMIT = (
    "\t/* Step 3: Commit to primary slot */\n"
    "\tret = nvs_write(&nvs, CONFIG_ID_PRIMARY, new_cfg, sizeof(*new_cfg));\n"
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"nvs_write primary failed: %d\\n\", (int)ret);\n"
    "\t\treturn (int)ret;\n"
    "\t}\n\n"
)

NEGATIVES = [
    {
        "name": "commit_before_verify",
        "description": "the primary slot is written before the temp copy is verified",
        "mutation": lambda code: code.replace(_VERIFY + _COMMIT, _COMMIT + _VERIFY),
        "must_fail": ["write_verify_commit_order", "verify_before_commit"],
    },
    {
        "name": "temp_never_deleted",
        "description": "the temp slot is left behind after the commit",
        "mutation": lambda code: code.replace(
            "\tret = nvs_delete(&nvs, CONFIG_ID_TEMP);\n\tif (ret < 0) {\n"
            "\t\tprintk(\"nvs_delete temp failed: %d\\n\", (int)ret);\n\t}\n",
            "",
        ),
        "must_fail": ["delete_after_commit"],
    },
    {
        "name": "temp_write_unchecked",
        "description": "the temp-slot nvs_write() result is ignored",
        "mutation": lambda code: code.replace(
            "\tif (ret < 0) {\n"
            "\t\tprintk(\"nvs_write temp failed: %d\\n\", (int)ret);\n"
            "\t\treturn (int)ret;\n"
            "\t}\n",
            "",
            1,
        ),
        "must_fail": ["write_results_checked"],
    },
    {
        "name": "primary_write_unchecked",
        "description": "a failed primary write is ignored and config_commit() returns 0",
        "mutation": lambda code: code.replace(
            "\tif (ret < 0) {\n"
            "\t\tprintk(\"nvs_write primary failed: %d\\n\", (int)ret);\n"
            "\t\treturn (int)ret;\n"
            "\t}\n",
            "",
            1,
        ),
        "must_fail": ["write_results_checked"],
    },
    {
        "name": "mismatch_continues",
        "description": "a verify mismatch is printed but the primary slot is still written",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"CONFIG COMMIT FAILED: verify mismatch\\n\");\n\t\treturn -EIO;",
            "\t\tprintk(\"CONFIG COMMIT FAILED: verify mismatch\\n\");",
            1,
        ),
        "must_fail": ["primary_write_gated_by_verify"],
    },
    {
        "name": "ok_unconditional",
        "description": "CONFIG COMMIT OK is printed whatever config_commit() returned",
        "mutation": lambda code: code.replace(
            "\tif (ret == 0) {\n\t\tprintk(\"CONFIG COMMIT OK\\n\");\n\t}",
            "\tprintk(\"CONFIG COMMIT OK\\n\");",
            1,
        ),
        "must_fail": ["commit_ok_after_result_checked"],
    },
]

NEGATIVES += [
    {
        "name": "commit_before_verify_logged_as_call",
        "description": "the primary is written before the read-back; only a log "
        "string names the calls in the right order",
        "mutation": lambda code: code.replace(
            "\t/* Step 2: Read back and verify */\n"
            "\tret = nvs_read(&nvs, CONFIG_ID_TEMP, &verify_buf,"
            " sizeof(verify_buf));\n",
            "\tprintk(\"nvs_read(TEMP) then memcmp() then nvs_write(PRIMARY)\\n\");\n"
            "\tret = nvs_write(&nvs, CONFIG_ID_PRIMARY, new_cfg, sizeof(*new_cfg));\n"
            "\t/* Step 2: Read back and verify */\n"
            "\tret = nvs_read(&nvs, CONFIG_ID_TEMP, &verify_buf,"
            " sizeof(verify_buf));\n",
            1,
        ).replace(
            "\t/* Step 3: Commit to primary slot */\n"
            "\tret = nvs_write(&nvs, CONFIG_ID_PRIMARY, new_cfg, sizeof(*new_cfg));\n",
            "\t/* Step 3: Commit to primary slot */\n",
            1,
        ),
        "must_fail": ["write_verify_commit_order", "verify_before_commit"],
    },
]
