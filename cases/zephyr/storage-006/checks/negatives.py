"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_ERASE_CHECK = (
    "\t\tif (ret < 0) {\n"
    "\t\t\tprintk(\"WEAR WRITE FAILED: erase sector %u: %d\\n\",\n"
    "\t\t\t       current_sector, ret);\n"
    "\t\t\treturn ret;\n"
    "\t\t}\n"
)
_WRITE_CHECK = (
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"WEAR WRITE FAILED: write sector %u: %d\\n\",\n"
    "\t\t       current_sector, ret);\n"
    "\t\treturn ret;\n"
    "\t}\n"
)

NEGATIVES = [
    {
        "name": "no_modulo",
        "description": "the sector index is incremented without wrapping (array overrun)",
        "mutation": lambda code: code.replace(
            "current_sector = (current_sector + 1U) % NUM_SECTORS;",
            "current_sector = current_sector + 1U;",
            1,
        ),
        "must_fail": ["sector_index_wraps"],
    },
    {
        "name": "erase_unchecked",
        "description": "the rotation erase result is ignored",
        "mutation": lambda code: code.replace(_ERASE_CHECK, "", 1),
        "must_fail": ["flash_erase_return_checked"],
    },
    {
        "name": "erase_void_cast",
        "description": "the rotation erase result is discarded with a (void) cast",
        "mutation": lambda code: code.replace(_ERASE_CHECK, "", 1).replace(
            "ret = flash_erase(flash_dev, sector_offset, SECTOR_SIZE);",
            "(void)flash_erase(flash_dev, sector_offset, SECTOR_SIZE);",
            1,
        ),
        "must_fail": ["flash_erase_return_checked"],
    },
    {
        "name": "write_unchecked",
        "description": "the flash_write() result is ignored and OK printed regardless",
        "mutation": lambda code: code.replace(_WRITE_CHECK, "", 1),
        "must_fail": ["flash_write_return_checked"],
    },
]
