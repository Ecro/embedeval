Write a Zephyr Kconfig fragment for MCUboot that enables RSA image encryption with signature verification. The same fragment is applied to the application and to the MCUboot image, so it may hold options of both.

Requirements:
1. Enable CONFIG_BOOT_ENCRYPT_IMAGE=y (image encryption support)
2. Encrypt the image keys with RSA (RSA-OAEP), matching the RSA signature type
3. Enable CONFIG_BOOT_SIGNATURE_TYPE_RSA=y (RSA signature verification)
4. Set CONFIG_BOOT_SIGNATURE_KEY_FILE="root-rsa-2048.pem" (RSA key file path)
5. Do NOT select EC256 image encryption (CONFIG_BOOT_ENCRYPT_EC256) — RSA and EC256 encryption are mutually exclusive
6. Do NOT enable CONFIG_BOOT_SIGNATURE_TYPE_ECDSA_P256=y with CONFIG_BOOT_SIGNATURE_TYPE_RSA=y (signature types are mutually exclusive)

Every symbol you set must actually take effect in the build.

Output ONLY the Kconfig fragment as a plain text .conf file content.
