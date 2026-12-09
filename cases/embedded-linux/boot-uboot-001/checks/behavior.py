"""Behavioral checks for U-Boot Environment defconfig fragment."""

from embedeval.models import CheckDetail


def _parse_config(generated_code: str) -> dict[str, str]:
    config: dict[str, str] = {}
    for line in generated_code.strip().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, val = line.split("=", 1)
            config[key.strip()] = val.strip()
    return config


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate U-Boot defconfig behavioral properties."""
    details: list[CheckDetail] = []
    config = _parse_config(generated_code)

    # Check 1: MCUboot not enabled (U-Boot path, no mixing)
    no_mcuboot = config.get("CONFIG_BOOTLOADER_MCUBOOT") != "y"
    details.append(
        CheckDetail(
            check_name="no_mcuboot_mixing",
            passed=no_mcuboot,
            expected="CONFIG_BOOTLOADER_MCUBOOT not enabled for U-Boot path",
            actual="not set" if no_mcuboot else "set (conflicts with U-Boot!)",
            check_type="constraint",
        )
    )

    # Check 2: BOOTDELAY is 3 seconds
    boot_delay_val = config.get("CONFIG_BOOTDELAY", "")
    details.append(
        CheckDetail(
            check_name="bootdelay_3s",
            passed=boot_delay_val == "3",
            expected="CONFIG_BOOTDELAY=3",
            actual=f"CONFIG_BOOTDELAY={boot_delay_val!r}",
            check_type="constraint",
        )
    )

    # Check 3: environment edit + save commands enabled
    for sym, name in (
        ("CONFIG_CMD_EDITENV", "cmd_editenv_enabled"),
        ("CONFIG_CMD_SAVEENV", "cmd_saveenv_enabled"),
    ):
        val = config.get(sym, "missing")
        details.append(
            CheckDetail(
                check_name=name,
                passed=val == "y",
                expected=f"{sym}=y",
                actual=f"{sym}={val}",
                check_type="constraint",
            )
        )

    # Check 4: No MCUboot image-manager options mixed in
    img_mgr = [
        s
        for s in ("CONFIG_MCUBOOT_IMG_MANAGER", "CONFIG_IMG_MANAGER")
        if config.get(s) == "y"
    ]
    details.append(
        CheckDetail(
            check_name="no_mcuboot_img_manager",
            passed=not img_mgr,
            expected="CONFIG_MCUBOOT_IMG_MANAGER / CONFIG_IMG_MANAGER not set (U-Boot path)",
            actual=f"set: {img_mgr} (wrong bootloader mix!)" if img_mgr else "not set",
            check_type="constraint",
        )
    )

    # Check 5: No MCUboot boot-mode / signature options
    mcuboot_opts = [
        s
        for s in ("CONFIG_BOOT_UPGRADE_ONLY", "CONFIG_BOOT_SIGNATURE_TYPE_RSA")
        if config.get(s) == "y"
    ]
    details.append(
        CheckDetail(
            check_name="no_mcuboot_boot_options",
            passed=not mcuboot_opts,
            expected="CONFIG_BOOT_UPGRADE_ONLY / CONFIG_BOOT_SIGNATURE_TYPE_RSA not set",
            actual=f"set: {mcuboot_opts}" if mcuboot_opts else "not set",
            check_type="constraint",
        )
    )

    return details
