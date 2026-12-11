Write a Zephyr Kconfig fragment that configures MCUboot for a dual-core system with a main application image and a network core image. The same fragment is applied to the application and to the MCUboot image, so it may hold options of both.

Requirements:
1. Enable CONFIG_BOOTLOADER_MCUBOOT=y
2. Set CONFIG_UPDATEABLE_IMAGE_NUMBER=2 (both images are updateable)
3. Enable CONFIG_FLASH=y (required for multi-image storage)
4. Do NOT enable CONFIG_SINGLE_APPLICATION_SLOT (incompatible with multi-image)

Every symbol you set must actually take effect in the build.

Output ONLY the Kconfig fragment as plain text .conf file content.
