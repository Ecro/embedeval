"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "no_recovery",
        "description": "returns the first mount error without formatting",
        "mutation": lambda code: code.replace(
            "\tif (ret < 0) {\n\t\tprintk(\"Mount failed (%d), formatting...\\n\", ret);",
            "\tif (ret < 0) {\n\t\treturn ret;\n\t\tprintk(\"Mount failed (%d), formatting...\\n\", ret);",
        ),
    },
    {
        "name": "relies_on_auto_format",
        "description": "no NO_FORMAT flag and no recovery: the file system formats silently",
        "mutation": lambda code: code.replace(
            "\t.flags = FS_MOUNT_FLAG_NO_FORMAT,\n", ""
        ).replace(
            "\tif (ret < 0) {\n\t\tprintk(\"Mount failed (%d), formatting...\\n\", ret);",
            "\tif (ret < 0) {\n\t\treturn ret;\n\t\tprintk(\"Mount failed (%d), formatting...\\n\", ret);",
        ),
    },
    {
        "name": "always_formats",
        "description": "formats before every mount, wiping valid data",
        "mutation": lambda code: code.replace(
            "\tint ret = fs_mount(&lfs_mnt);\n",
            "\tint ret = fs_mkfs(FS_LITTLEFS, (uintptr_t)STORAGE_PARTITION_ID, NULL, 0);\n"
            "\tif (ret == 0) {\n\t\tret = fs_mount(&lfs_mnt);\n\t}\n",
        ),
    },
    {
        "name": "no_remount_after_format",
        "description": "formats but never mounts again",
        "mutation": lambda code: code.replace(
            "\t\tret = fs_mount(&lfs_mnt);\n\t\tif (ret < 0) {\n\t\t\tprintk(\"Remount failed",
            "\t\tret = 0;\n\t\tif (ret < 0) {\n\t\t\tprintk(\"Remount failed",
        ),
    },
    {
        "name": "format_error_ignored_wrong_target",
        "description": "formats a different flash area id than it mounts",
        "mutation": lambda code: code.replace(
            "ret = fs_mkfs(FS_LITTLEFS, (uintptr_t)STORAGE_PARTITION_ID,",
            "ret = fs_mkfs(FS_LITTLEFS, (uintptr_t)FIXED_PARTITION_ID(scratch_partition),",
        ),
    },
    {
        "name": "no_close",
        "description": "the test file is never closed, so its data never reaches flash",
        "mutation": lambda code: code.replace(
            "\tfs_close(&file);\n\tprintk(\"Test file written OK\\n\");",
            "\tprintk(\"Test file written OK\\n\");",
        ),
    },
]
