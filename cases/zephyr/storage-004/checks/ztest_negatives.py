"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "write_without_erase",
        "description": "writes over old data without erasing",
        "mutation": lambda code: code.replace(
            "ret = flash_area_erase(fa, 0, SECTOR_SIZE);", "ret = 0;"
        ),
    },
    {
        "name": "erases_next_sector",
        "description": "erases the second sector instead of the first",
        "mutation": lambda code: code.replace(
            "ret = flash_area_erase(fa, 0, SECTOR_SIZE);",
            "ret = flash_area_erase(fa, SECTOR_SIZE, SECTOR_SIZE);",
        ),
    },
    {
        "name": "wrong_offset",
        "description": "writes at offset 4",
        "mutation": lambda code: code.replace(
            "ret = flash_area_write(fa, 0, &write_val, sizeof(write_val));",
            "ret = flash_area_write(fa, 4, &write_val, sizeof(write_val));",
        ).replace(
            "ret = flash_area_read(fa, 0, &read_val, sizeof(read_val));",
            "ret = flash_area_read(fa, 4, &read_val, sizeof(read_val));",
        ),
    },
    {
        "name": "half_word_written",
        "description": "writes only the low half of the value",
        "mutation": lambda code: code.replace(
            "ret = flash_area_write(fa, 0, &write_val, sizeof(write_val));",
            "ret = flash_area_write(fa, 0, &write_val, 2);",
        ).replace("\t\treturn -EIO;\n\t}\n\n\treturn 0;", "\t}\n\n\treturn 0;"),
    },
]
