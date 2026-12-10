"""Negative tests for kconfig-005 (TLS sockets with built-in MbedTLS)."""

import re

NEGATIVES = [
    {
        "name": "tls_credentials_disabled",
        "description": "Credential management explicitly off — the imply from SOCKOPT_TLS no longer applies.",
        "mutation": lambda code: code.replace("CONFIG_TLS_CREDENTIALS=y", "CONFIG_TLS_CREDENTIALS=n"),
        "must_fail": ["tls_credentials_enabled", "all_required_configs_enabled"],
    },
    {
        "name": "no_tls_sockopt_no_mbedtls",
        "description": "Neither TLS socket options nor MbedTLS: nothing selects the TLS backend.",
        "mutation": lambda code: re.sub(
            r"^CONFIG_(?:NET_SOCKETS_SOCKOPT_TLS|MBEDTLS)=y[ \t]*$\n?", "", code, flags=re.MULTILINE
        ),
        "must_fail": [
            "net_sockets_sockopt_tls_enabled",
            "mbedtls_enabled",
            "mbedtls_builtin_requires_mbedtls",
            "all_required_configs_enabled",
        ],
    },
    {
        "name": "external_mbedtls",
        "description": "External prebuilt MbedTLS chosen instead of the built-in one.",
        "mutation": lambda code: code.replace("CONFIG_MBEDTLS_BUILTIN=y", "CONFIG_MBEDTLS_LIBRARY=y"),
        "must_fail": ["mbedtls_builtin_enabled", "all_required_configs_enabled"],
    },
]
