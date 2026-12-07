"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "no_seek_before_read",
        "description": "reads at end of file without seeking back",
        "mutation": lambda code: code.replace(
            "ret = fs_seek(&file, 0, FS_SEEK_SET);", "ret = 0;"
        ),
    },
    {
        "name": "short_write",
        "description": "writes one byte less than the string",
        "mutation": lambda code: code.replace(
            "bytes = fs_write(&file, write_buf, strlen(write_buf));",
            "bytes = fs_write(&file, write_buf, strlen(write_buf) - 1);",
        ),
    },
    {
        "name": "wrong_path",
        "description": "writes /lfs/test.dat",
        "mutation": lambda code: code.replace('"/lfs/test.txt"', '"/lfs/test.dat"'),
    },
    {
        "name": "verify_ignored",
        "description": "returns success after reading back the wrong data",
        "mutation": lambda code: code.replace(
            "bytes = fs_write(&file, write_buf, strlen(write_buf));",
            'bytes = fs_write(&file, "HELLO", 5);',
        ).replace("\t\treturn -EIO;\n\t}\n\n\treturn 0;", "\t}\n\n\treturn 0;"),
    },
]
