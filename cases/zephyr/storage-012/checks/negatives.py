"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "stops_after_10_cycles",
        "description": "the logger runs a fixed 10 cycles and returns, not for years",
        "mutation": lambda code: code.replace(
            "    while (true) {\n",
            "    for (uint32_t cycle = 0U; cycle < 10U; cycle++) {\n",
            1,
        ),
        "must_fail": ["logging_loop_unbounded"],
    },
    {
        "name": "breaks_after_100_samples",
        "description": "the logger leaves its loop once 100 samples have been taken",
        "mutation": lambda code: code.replace(
            "        k_sleep(WRITE_INTERVAL);\n",
            "        if (sample_count >= 100U) {\n            break;\n        }\n\n"
            "        k_sleep(WRITE_INTERVAL);\n",
            1,
        ),
        "must_fail": ["logging_loop_unbounded"],
    },
    {
        "name": "mount_unchecked",
        "description": "nvs_mount() failure ignored; writes go to an unmounted store",
        "mutation": lambda code: code.replace(
            "    ret = nvs_mount(&fs);\n    if (ret < 0) {\n"
            "        printk(\"nvs_mount failed: %d\\n\", ret);\n        return ret;\n    }",
            "    (void)nvs_mount(&fs);",
            1,
        ),
        "must_fail": ["mount_result_checked"],
    },
    {
        "name": "full_aborts_logger",
        "description": "any write error, ENOSPC included, terminates the logger",
        "mutation": lambda code: code.replace(
            "        if (ret < 0 && ret != -ENOSPC) {\n"
            "            printk(\"Write error %d \u2014 continuing\\n\", ret);\n        }",
            "        if (ret < 0) {\n            printk(\"Write error %d\\n\", ret);\n"
            "            return ret;\n        }",
            1,
        ),
        "must_fail": ["write_error_does_not_stop_logger"],
    },
]

NEGATIVES += [
    {
        "name": "signed_sample_counter",
        "description": (
            "the persisted sample counter is a signed int (UB on wrap); only a "
            "for-loop index is uint32_t"
        ),
        "mutation": lambda code: code.replace("uint32_t", "int").replace(
            "    while (true) {\n",
            "    for (uint32_t warm = 0U; warm < 3U; warm++) {\n"
            "        k_busy_wait(1);\n    }\n\n    while (true) {\n",
            1,
        ),
        "must_fail": ["unsigned_counter_type"],
    },
]

NEGATIVES += [
    {
        "name": "write_error_breaks_logger",
        "description": "a failed write (through the write_sample() helper) breaks "
        "out of the logging loop",
        "mutation": lambda code: code.replace(
            "        if (ret < 0 && ret != -ENOSPC) {\n"
            "            printk(\"Write error %d — continuing\\n\", ret);\n        }",
            "        if (ret < 0) {\n            break;\n        }",
            1,
        ),
        "must_fail": ["write_error_does_not_stop_logger"],
    },
]
