"""Negative tests for kconfig-004 (deferred logging, UART + FS backends)."""

import re

NEGATIVES = [
    {
        "name": "buffer_size_2048",
        "description": "CONFIG_LOG_BUFFER_SIZE=2048 — the prompt asks for 1024 bytes.",
        "mutation": lambda code: code.replace("CONFIG_LOG_BUFFER_SIZE=1024", "CONFIG_LOG_BUFFER_SIZE=2048"),
        "must_fail": ["log_buffer_size_1024"],
    },
    {
        "name": "drop_fs_backend",
        "description": "No filesystem backend — only half of the two backends the prompt asks for.",
        "mutation": lambda code: re.sub(r"^CONFIG_LOG_BACKEND_FS=y[ \t]*$\n?", "", code, flags=re.MULTILINE),
        "must_fail": [
            "log_backend_fs_enabled",
            "log_backend_fs_with_file_system",
            "all_required_configs_enabled",
        ],
    },
    {
        "name": "fs_backend_without_file_system",
        "description": "LOG_BACKEND_FS without FILE_SYSTEM — unmet dependency, Kconfig silently drops the backend.",
        "mutation": lambda code: re.sub(r"^CONFIG_FILE_SYSTEM=y[ \t]*$\n?", "", code, flags=re.MULTILINE),
        "must_fail": ["log_backend_fs_with_file_system"],
    },
    {
        "name": "immediate_mode",
        "description": "Immediate mode instead of deferred.",
        "mutation": lambda code: code.replace("CONFIG_LOG_MODE_DEFERRED=y", "CONFIG_LOG_MODE_IMMEDIATE=y"),
        "must_fail": ["log_mode_deferred_enabled", "no_log_mode_immediate_conflict"],
    },
    {
        "name": "uart_backend_disabled",
        "description": "UART backend explicitly off — its default y no longer applies.",
        "mutation": lambda code: code.replace("CONFIG_LOG_BACKEND_UART=y", "CONFIG_LOG_BACKEND_UART=n"),
        "must_fail": ["log_backend_uart_enabled", "all_required_configs_enabled"],
    },
    {
        "name": "uart_backend_unset_console_off",
        "description": "UART backend left unset while the UART console it depends on is turned off.",
        "mutation": lambda code: code.replace("CONFIG_LOG_BACKEND_UART=y", "CONFIG_UART_CONSOLE=n"),
        "must_fail": ["log_backend_uart_enabled", "all_required_configs_enabled"],
    },
]
