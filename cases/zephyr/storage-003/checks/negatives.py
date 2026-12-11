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

NEGATIVES += [
    {
        "name": "helper_read_error_printed_then_used",
        "description": "fs_read() moves into a helper that returns its result; main "
        "prints the failure and goes on to close and compare the buffer",
        "mutation": lambda code: code.replace(
            "int main(void)\n",
            "static ssize_t read_back(struct fs_file_t *f, char *b, size_t n)\n"
            "{\n\treturn fs_read(f, b, n);\n}\n\nint main(void)\n",
            1,
        ).replace(
            "\tbytes = fs_read(&file, read_buf, sizeof(read_buf) - 1);\n\tif (bytes < 0) {\n"
            '\t\tprintk("fs_read failed: %d\\n", (int)bytes);\n\t\tfs_close(&file);\n'
            "\t\treturn (int)bytes;\n\t}\n",
            "\tbytes = read_back(&file, read_buf, sizeof(read_buf) - 1);\n\tif (bytes < 0) {\n"
            '\t\tprintk("fs_read failed: %d\\n", (int)bytes);\n\t}\n',
            1,
        ),
        "must_fail": ["read_result_checked"],
    },
]

NEGATIVES += [
    {
        "name": "helper_swallows_read_error",
        "description": "fs_read() moves into a helper that prints a failure and returns 0, "
        "so main's check of the helper never sees the error",
        "mutation": lambda code: code.replace(
            "int main(void)\n",
            "static int read_back(struct fs_file_t *f, char *b, size_t n)\n{\n"
            "\tssize_t r = fs_read(f, b, n);\n\n\tif (r < 0) {\n"
            '\t\tprintk("fs_read failed: %d\\n", (int)r);\n\t}\n\treturn 0;\n}\n\n'
            "int main(void)\n",
            1,
        ).replace(
            "\tbytes = fs_read(&file, read_buf, sizeof(read_buf) - 1);\n\tif (bytes < 0) {\n",
            "\tbytes = read_back(&file, read_buf, sizeof(read_buf) - 1);\n\tif (bytes < 0) {\n",
            1,
        ),
        "must_fail": ["read_result_checked"],
    },
]
