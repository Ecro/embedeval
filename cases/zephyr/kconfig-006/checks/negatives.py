"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "no_mcuboot",
        "description": "MCUboot integration dropped from the hardened fragment",
        "mutation": lambda code: code.replace("CONFIG_BOOTLOADER_MCUBOOT=y\n", ""),
        "must_fail": ["all_required_security_configs_enabled"],
    },
    {
        "name": "mcuboot_disabled",
        "description": "MCUboot explicitly set to n",
        "mutation": lambda code: code.replace(
            "CONFIG_BOOTLOADER_MCUBOOT=y", "CONFIG_BOOTLOADER_MCUBOOT=n"
        ),
        "must_fail": ["all_required_security_configs_enabled"],
    },
]
