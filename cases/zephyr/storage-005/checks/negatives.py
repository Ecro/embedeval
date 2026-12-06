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
