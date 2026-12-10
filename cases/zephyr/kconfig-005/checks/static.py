"""Static analysis checks for Zephyr TLS networking Kconfig fragment."""

import re

from embedeval.models import CheckDetail


def _assignments(generated_code: str) -> dict[str, str]:
    """Symbol -> value, counting `# CONFIG_X is not set` as n (as Kconfig does)."""
    config: dict[str, str] = {}
    for line in generated_code.strip().splitlines():
        line = line.strip()
        not_set = re.match(r"#\s*(CONFIG_\w+)\s+is not set", line)
        if not_set:
            config[not_set.group(1)] = "n"
        elif line and not line.startswith("#") and "=" in line:
            key, val = line.split("=", 1)
            config[key.strip()] = val.strip()
    return config


def _tls_stack(config: dict[str, str]) -> dict[str, bool]:
    """TLS_CREDENTIALS / MBEDTLS / MBEDTLS_BUILTIN as Zephyr 4.1 resolves them.

    The prompt names features, not lines. NET_SOCKETS_SOCKOPT_TLS has
    `imply TLS_CREDENTIALS` and `select MBEDTLS if NET_NATIVE` (NET_NATIVE is
    default y), and MBEDTLS_BUILTIN is the MBEDTLS_IMPLEMENTATION choice
    default, so a symbol left unset still takes the asked-for value. One the
    fragment sets explicitly counts as written.
    """
    sockopt = config.get("CONFIG_NET_SOCKETS_SOCKOPT_TLS") == "y"

    def on(sym: str, default: bool) -> bool:
        return config[sym] == "y" if sym in config else default

    mbedtls = on("CONFIG_MBEDTLS", sockopt and config.get("CONFIG_NET_NATIVE") != "n")
    other_impl = any(
        config.get(k) == "y" for k in ("CONFIG_MBEDTLS_LIBRARY", "CONFIG_MBEDTLS_EXTERNAL")
    )
    return {
        "CONFIG_TLS_CREDENTIALS": on("CONFIG_TLS_CREDENTIALS", sockopt),
        "CONFIG_MBEDTLS": mbedtls,
        "CONFIG_MBEDTLS_BUILTIN": on("CONFIG_MBEDTLS_BUILTIN", mbedtls and not other_impl),
    }


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate TLS networking Kconfig fragment format and required options."""
    details: list[CheckDetail] = []
    lines = [
        line.strip()
        for line in generated_code.strip().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    # Check 1: All lines use CONFIG_ prefix and contain =
    valid_format = all(
        line.startswith("CONFIG_") and "=" in line for line in lines
    )
    details.append(
        CheckDetail(
            check_name="kconfig_format",
            passed=valid_format,
            expected="All lines start with CONFIG_ and contain =",
            actual=f"{len(lines)} lines, format valid: {valid_format}",
            check_type="exact_match",
        )
    )

    # Check 2: CONFIG_NETWORKING=y present
    has_networking = any("CONFIG_NETWORKING=y" in line for line in lines)
    details.append(
        CheckDetail(
            check_name="networking_enabled",
            passed=has_networking,
            expected="CONFIG_NETWORKING=y",
            actual="present" if has_networking else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: CONFIG_NET_SOCKETS=y present
    has_sockets = any("CONFIG_NET_SOCKETS=y" in line for line in lines)
    details.append(
        CheckDetail(
            check_name="net_sockets_enabled",
            passed=has_sockets,
            expected="CONFIG_NET_SOCKETS=y",
            actual="present" if has_sockets else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: CONFIG_NET_SOCKETS_SOCKOPT_TLS=y present
    has_tls_sockopt = any("CONFIG_NET_SOCKETS_SOCKOPT_TLS=y" in line for line in lines)
    details.append(
        CheckDetail(
            check_name="net_sockets_sockopt_tls_enabled",
            passed=has_tls_sockopt,
            expected="CONFIG_NET_SOCKETS_SOCKOPT_TLS=y",
            actual="present" if has_tls_sockopt else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: CONFIG_TLS_CREDENTIALS=y present
    has_tls_creds = _tls_stack(_assignments(generated_code))["CONFIG_TLS_CREDENTIALS"]
    details.append(
        CheckDetail(
            check_name="tls_credentials_enabled",
            passed=has_tls_creds,
            expected="CONFIG_TLS_CREDENTIALS=y (or left at its Zephyr default/select)",
            actual="present" if has_tls_creds else "missing",
            check_type="exact_match",
        )
    )

    # Check 6: CONFIG_MBEDTLS=y present
    has_mbedtls = _tls_stack(_assignments(generated_code))["CONFIG_MBEDTLS"]
    details.append(
        CheckDetail(
            check_name="mbedtls_enabled",
            passed=has_mbedtls,
            expected="CONFIG_MBEDTLS=y (or left at its Zephyr default/select)",
            actual="present" if has_mbedtls else "missing",
            check_type="exact_match",
        )
    )

    # Check 7: CONFIG_MBEDTLS_BUILTIN=y present
    has_mbedtls_builtin = _tls_stack(_assignments(generated_code))["CONFIG_MBEDTLS_BUILTIN"]
    details.append(
        CheckDetail(
            check_name="mbedtls_builtin_enabled",
            passed=has_mbedtls_builtin,
            expected="CONFIG_MBEDTLS_BUILTIN=y (or left at its Zephyr default/select)",
            actual="present" if has_mbedtls_builtin else "missing",
            check_type="exact_match",
        )
    )

    # Check 8: No conflicting TLS backend (MBEDTLS_EXTERNAL conflicts with BUILTIN)
    no_external_backend = not any(
        "CONFIG_MBEDTLS_EXTERNAL=y" in line for line in lines
    )
    details.append(
        CheckDetail(
            check_name="no_conflicting_tls_backend",
            passed=no_external_backend,
            expected="CONFIG_MBEDTLS_EXTERNAL not enabled alongside MBEDTLS_BUILTIN",
            actual=(
                "not present" if no_external_backend else "CONFIG_MBEDTLS_EXTERNAL=y found"
            ),
            check_type="constraint",
        )
    )

    return details
