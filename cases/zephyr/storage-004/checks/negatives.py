"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_FINAL_CLOSE = "\t}\n\n\tflash_area_close(fa);\n\n\tif (read_val"

NEGATIVES = [
    {
        "name": "no_final_close",
        "description": "the success path never closes the flash area",
        "mutation": lambda code: code.replace(_FINAL_CLOSE, "\t}\n\n\tif (read_val"),
        "must_fail": ["area_closed_after_all_operations"],
    },
    {
        "name": "close_before_read",
        "description": "the area is closed before it is read back",
        "mutation": lambda code: code.replace(
            "\tret = flash_area_read(", "\tflash_area_close(fa);\n\tret = flash_area_read("
        ).replace(_FINAL_CLOSE, "\t}\n\n\tif (read_val"),
        "must_fail": ["area_closed_after_all_operations"],
    },
    {
        "name": "error_path_leaks_area",
        "description": "the read-error path returns without closing the area",
        "mutation": lambda code: code.replace(
            'printk("flash_area_read failed: %d\\n", ret);\n\t\tflash_area_close(fa);',
            'printk("flash_area_read failed: %d\\n", ret);',
        ),
        "must_fail": ["area_closed_after_all_operations"],
    },
    {
        "name": "verify_always_ok",
        "description": "the read value is compared with itself",
        "mutation": lambda code: code.replace(
            "if (read_val == write_val) {", "if (read_val == read_val) {"
        ),
        "must_fail": ["verify_compares_read_value"],
    },
    {
        "name": "write_error_unchecked",
        "description": "flash_area_write() result ignored",
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("flash_area_write failed: %d\\n", ret);\n'
            "\t\tflash_area_close(fa);\n\t\treturn ret;\n\t}\n",
            "",
        ),
        "must_fail": ["write_result_checked"],
    },
    {
        "name": "erase_error_continues",
        "description": "a failed erase is printed, then the write goes ahead",
        "mutation": lambda code: code.replace(
            'printk("flash_area_erase failed: %d\\n", ret);\n'
            "\t\tflash_area_close(fa);\n\t\treturn ret;",
            'printk("flash_area_erase failed: %d\\n", ret);',
        ),
        "must_fail": ["erase_result_checked"],
    },
]
