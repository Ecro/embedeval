"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "mount_error_ignored",
        "description": "a failed fs_mount() is printed and main carries on",
        "mutation": lambda code: code.replace(
            'printk("fs_mount failed: %d\\n", ret);\n\t\treturn ret;',
            'printk("fs_mount failed: %d\\n", ret);',
        ),
        "must_fail": ["mount_result_checked"],
    },
    {
        "name": "no_close_on_write_error",
        "description": "the write-error path returns with the file still open",
        "mutation": lambda code: code.replace(
            'printk("fs_write failed: %d\\n", (int)bytes);\n\t\tfs_close(&file);\n',
            'printk("fs_write failed: %d\\n", (int)bytes);\n',
        ),
        "must_fail": ["file_closed_on_every_path"],
    },
    {
        "name": "vacuous_compare",
        "description": "compares only the bytes read, so a 0-byte read verifies",
        "mutation": lambda code: code.replace(
            "strncmp(write_buf, read_buf, strlen(write_buf))",
            "strncmp(write_buf, read_buf, (size_t)bytes)",
        ),
        "must_fail": ["verify_not_vacuous"],
    },
    {
        "name": "read_error_ignored",
        "description": "a failed fs_read() is printed and main carries on",
        "mutation": lambda code: code.replace(
            'printk("fs_read failed: %d\\n", (int)bytes);\n\t\tfs_close(&file);\n'
            "\t\treturn (int)bytes;",
            'printk("fs_read failed: %d\\n", (int)bytes);',
        ),
        "must_fail": ["read_result_checked"],
    },
]
