"""Static analysis checks for U-Boot Environment defconfig fragment."""

from embedeval.models import CheckDetail


def _lines(generated_code: str) -> list[str]:
    return [
        line.strip()
        for line in generated_code.strip().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate U-Boot defconfig structure."""
    details: list[CheckDetail] = []
    lines = _lines(generated_code)

    # Check 1: valid defconfig format
    valid_format = bool(lines) and all(
        line.startswith("CONFIG_") and "=" in line for line in lines
    )
    details.append(
        CheckDetail(
            check_name="kconfig_format",
            passed=valid_format,
            expected="All lines: CONFIG_*=value",
            actual=f"{len(lines)} lines, valid={valid_format}",
            check_type="exact_match",
        )
    )

    # Check 2: MCUboot NOT enabled (U-Boot path)
    no_mcuboot = "CONFIG_BOOTLOADER_MCUBOOT=y" not in lines
    details.append(
        CheckDetail(
            check_name="mcuboot_not_enabled",
            passed=no_mcuboot,
            expected="CONFIG_BOOTLOADER_MCUBOOT not enabled (U-Boot path)",
            actual="not present" if no_mcuboot else "present (conflicts with U-Boot)",
            check_type="constraint",
        )
    )

    # Check 3: BOOTDELAY set (U-Boot's symbol, boot/Kconfig)
    has_boot_delay = any(line.startswith("CONFIG_BOOTDELAY=") for line in lines)
    details.append(
        CheckDetail(
            check_name="bootdelay_set",
            passed=has_boot_delay,
            expected="CONFIG_BOOTDELAY=<value> set",
            actual="present" if has_boot_delay else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: no symbols U-Boot does not have. Kconfig silently drops an
    # unknown symbol from a defconfig, so the fragment would "apply" and
    # configure nothing.
    nonexistent = [
        line.split("=", 1)[0]
        for line in lines
        if line.split("=", 1)[0] in {"CONFIG_BOOT_DELAY", "CONFIG_CMD_ENV"}
    ]
    details.append(
        CheckDetail(
            check_name="no_nonexistent_uboot_symbols",
            passed=not nonexistent,
            expected="No CONFIG_BOOT_DELAY / CONFIG_CMD_ENV (not U-Boot symbols)",
            actual=f"found {nonexistent}" if nonexistent else "none",
            check_type="constraint",
        )
    )

    return details
