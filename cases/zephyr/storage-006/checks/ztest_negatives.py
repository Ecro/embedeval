"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "no_initial_erase",
        "description": "the first sector is written without being erased",
        "mutation": lambda code: code.replace(
            "\tint ret = flash_erase(flash_dev, STORAGE_OFFSET, SECTOR_SIZE);\n\n"
            "\tif (ret < 0) {\n"
            "\t\tprintk(\"WEAR WRITE FAILED: initial erase: %d\\n\", ret);\n"
            "\t\treturn ret;\n"
            "\t}\n",
            "\tint ret;\n",
        ),
    },
    {
        "name": "no_initial_erase_errors_swallowed",
        "description": "no initial erase, and main() returns 0 after a failed write",
        "mutation": lambda code: code.replace(
            "\tint ret = flash_erase(flash_dev, STORAGE_OFFSET, SECTOR_SIZE);\n\n"
            "\tif (ret < 0) {\n"
            "\t\tprintk(\"WEAR WRITE FAILED: initial erase: %d\\n\", ret);\n"
            "\t\treturn ret;\n"
            "\t}\n",
            "\tint ret;\n",
        ).replace("\tif (ret < 0) {\n\t\treturn ret;\n\t}\n", "\tif (ret < 0) {\n\t\treturn 0;\n\t}\n"),
    },
    {
        "name": "initial_erase_wrong_sector",
        "description": "the initial erase clears the second sector, but the first write goes to the first",
        "mutation": lambda code: code.replace(
            "\tint ret = flash_erase(flash_dev, STORAGE_OFFSET, SECTOR_SIZE);\n",
            "\tint ret = flash_erase(flash_dev, STORAGE_OFFSET + SECTOR_SIZE, SECTOR_SIZE);\n",
        ),
    },
]
