Write a Zephyr Kconfig fragment for MCUboot that enables downgrade protection using build number version comparison.

Requirements:
1. Enable CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER=y (use build number in version comparison for downgrade detection)
2. Enable CONFIG_BOOT_VALIDATE_SLOT0=y (validate primary slot before booting, required for downgrade protection to work)
3. Enable CONFIG_BOOTLOADER_MCUBOOT=y (MCUboot integration)
4. Enable CONFIG_BOOT_UPGRADE_ONLY=y (prevent reverting to older images once upgraded)
5. Do NOT enable CONFIG_SINGLE_APPLICATION_SLOT=y (incompatible with upgrade protection)
6. MCUboot itself must reject an update image whose version is lower than the installed one; every symbol you set must actually take effect

Output ONLY the Kconfig fragment as a plain text .conf file content.
