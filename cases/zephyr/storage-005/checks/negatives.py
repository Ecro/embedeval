"""Negative tests for storage-005 (NVS wear-leveling awareness)."""

_MOUNT = (
    "\tret = nvs_mount(&fs);\n"
    "\tif (ret < 0) {\n"
    '\t\tprintk("NVS mount failed: %d\\n", ret);\n'
    "\t\treturn ret;\n"
    "\t}\n\n"
)


def _mount_after_first_write(code: str) -> str:
    code = code.replace(_MOUNT, "", 1)
    anchor = "\tret = nvs_write(&fs, NVS_ID_B,"
    return code.replace(anchor, _MOUNT + anchor, 1)


NEGATIVES = [
    {
        "name": "write_before_mount",
        "mutation": _mount_after_first_write,
        "must_fail": ["mount_before_io"],
    },
    {
        "name": "large_sector_count_literal",
        "mutation": lambda code: code.replace(".sector_count = 2,", ".sector_count = 8,", 1),
        "must_fail": ["small_sector_count"],
    },
    {
        "name": "large_sector_count_define",
        "mutation": lambda code: code.replace(
            ".sector_count = 2,", ".sector_count = NVS_SECTORS,", 1
        ).replace("static struct nvs_fs fs", "#define NVS_SECTORS 8U\n\nstatic struct nvs_fs fs", 1),
        "must_fail": ["small_sector_count"],
    },
]

_PRECHECK = (
    "\t\tif (free_space < (ssize_t)sizeof(fill_val)) {\n"
    "\t\t\tprintk(\"Insufficient space, skipping write id=%u\\n\", id);\n"
    "\t\t\tbreak;\n"
    "\t\t}\n\n"
)

NEGATIVES += [
    {
        "name": "mount_unchecked",
        "description": "the nvs_mount() result is ignored",
        "mutation": lambda code: code.replace(_MOUNT, "\t(void)nvs_mount(&fs);\n\n", 1),
        "must_fail": ["mount_result_checked"],
    },
    {
        "name": "write_b_unchecked",
        "description": "the second entry's nvs_write() result is ignored",
        "mutation": lambda code: code.replace(
            "\tif (ret < 0) {\n"
            "\t\tprintk(\"NVS write B failed: %d\\n\", ret);\n"
            "\t\treturn ret;\n"
            "\t}\n",
            "",
            1,
        ),
        "must_fail": ["write_results_checked"],
    },
    {
        "name": "no_free_space_precheck",
        "description": "the fill loop writes without comparing free space with the entry size",
        "mutation": lambda code: code.replace(_PRECHECK, "", 1),
        "must_fail": ["free_space_checked_before_write"],
    },
]

# The delete runs only at start-up, before the writes: both free-space checks
# then report the same, unreclaimed space.
NEGATIVES += [
    {
        "name": "delete_before_writes_only",
        "description": "ID 1 is deleted before the writes, not between the free checks",
        "mutation": lambda code: code.replace(
            "\tret = nvs_delete(&fs, NVS_ID_A);", "\tret = 0;", 1
        ).replace(
            "\tret = nvs_write(&fs, NVS_ID_A,",
            "\t(void)nvs_delete(&fs, NVS_ID_A);\n\tret = nvs_write(&fs, NVS_ID_A,",
            1,
        ),
        "must_fail": ["delete_before_second_free_check"],
    },
]
