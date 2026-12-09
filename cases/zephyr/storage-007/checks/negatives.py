"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "mkfs_unchecked",
        "description": "the fs_mkfs() result is ignored",
        "mutation": lambda code: code.replace(
            "\t\tif (ret < 0) {\n"
            "\t\t\tprintk(\"Format failed: %d\\n\", ret);\n"
            "\t\t\treturn ret;\n"
            "\t\t}\n",
            "",
            1,
        ),
        "must_fail": ["mkfs_return_checked"],
    },
    {
        "name": "remount_unchecked",
        "description": "the result of the mount after formatting is ignored; returns 0",
        "mutation": lambda code: code.replace(
            "\t\tif (ret < 0) {\n"
            "\t\t\tprintk(\"Remount failed: %d\\n\", ret);\n"
            "\t\t\treturn ret;\n"
            "\t\t}\n",
            "",
            1,
        ),
        "must_fail": ["mount_return_checked"],
    },
    {
        "name": "remount_void_cast",
        "description": "the mount after formatting is cast to (void)",
        "mutation": lambda code: code.replace(
            "\t\tret = fs_mount(&lfs_mnt);\n"
            "\t\tif (ret < 0) {\n"
            "\t\t\tprintk(\"Remount failed: %d\\n\", ret);\n"
            "\t\t\treturn ret;\n"
            "\t\t}\n",
            "\t\t(void)fs_mount(&lfs_mnt);\n",
            1,
        ),
        "must_fail": ["mount_return_checked"],
    },
    {
        "name": "ok_printed_before_mount_checked",
        "description": "FS MOUNTED OK is printed before storage_mount()'s result is tested",
        "mutation": lambda code: code.replace(
            "\tret = storage_mount();\n"
            "\tif (ret < 0) {\n"
            "\t\treturn ret;\n"
            "\t}\n\n"
            "\tprintk(\"FS MOUNTED OK\\n\");",
            "\tret = storage_mount();\n"
            "\tprintk(\"FS MOUNTED OK\\n\");\n"
            "\tif (ret < 0) {\n"
            "\t\treturn ret;\n"
            "\t}\n",
            1,
        ),
        "must_fail": ["mounted_ok_after_result_checked"],
    },
]
