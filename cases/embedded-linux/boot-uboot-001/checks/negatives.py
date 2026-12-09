"""Negative tests for boot-uboot-001 (U-Boot environment defconfig)."""

import re

NEGATIVES = [
    {
        "name": "zephyr_style_boot_delay",
        "description": "CONFIG_BOOT_DELAY instead of CONFIG_BOOTDELAY — U-Boot has no such symbol; Kconfig drops it and the default delay stays.",
        "mutation": lambda code: code.replace("CONFIG_BOOTDELAY=", "CONFIG_BOOT_DELAY="),
        "must_fail": ["bootdelay_set", "bootdelay_3s", "no_nonexistent_uboot_symbols"],
    },
    {
        "name": "nonexistent_cmd_env",
        "description": "CONFIG_CMD_ENV=y instead of CMD_SAVEENV — not a U-Boot symbol; saveenv is not enabled.",
        "mutation": lambda code: code.replace("CONFIG_CMD_SAVEENV=y", "CONFIG_CMD_ENV=y"),
        "must_fail": ["cmd_saveenv_enabled", "no_nonexistent_uboot_symbols"],
    },
    {
        "name": "bootdelay_zero",
        "description": "CONFIG_BOOTDELAY=0 — autoboots with no delay instead of 3 s.",
        "mutation": lambda code: code.replace("CONFIG_BOOTDELAY=3", "CONFIG_BOOTDELAY=0"),
        "must_fail": ["bootdelay_3s"],
    },
    {
        "name": "drop_editenv",
        "description": "editenv not enabled.",
        "mutation": lambda code: re.sub(r"^CONFIG_CMD_EDITENV=y[ \t]*$\n?", "", code, flags=re.MULTILINE),
        "must_fail": ["cmd_editenv_enabled"],
    },
    {
        "name": "enable_mcuboot",
        "description": "Enables MCUboot on a U-Boot target.",
        "mutation": lambda code: code.rstrip("\n") + "\nCONFIG_BOOTLOADER_MCUBOOT=y\n",
        "must_fail": ["mcuboot_not_enabled", "no_mcuboot_mixing"],
    },
    {
        "name": "mix_img_manager",
        "description": "Mixes in the MCUboot image manager.",
        "mutation": lambda code: code.rstrip("\n") + "\nCONFIG_IMG_MANAGER=y\n",
        "must_fail": ["no_mcuboot_img_manager"],
    },
    {
        "name": "mix_upgrade_only",
        "description": "Mixes in MCUboot's upgrade-only mode.",
        "mutation": lambda code: code.rstrip("\n") + "\nCONFIG_BOOT_UPGRADE_ONLY=y\n",
        "must_fail": ["no_mcuboot_boot_options"],
    },
]
