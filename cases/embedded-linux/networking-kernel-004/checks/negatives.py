"""Negative tests for networking-kernel-004 (generic netlink family).

Reference: cases/embedded-linux/networking-kernel-004/reference/main.c
Checks:    cases/embedded-linux/networking-kernel-004/checks/{static,behavior}.py
"""

import re


def _drop_module_this_module(code: str) -> str:
    """Remove .module = THIS_MODULE — lifetime tracking broken."""
    return re.sub(r"\n\s*\.module\s*=\s*THIS_MODULE\s*,?\s*", "\n", code, count=1)


def _drop_n_ops(code: str) -> str:
    """Drop .n_ops — family thinks it has 0 commands."""
    return re.sub(r"\n\s*\.n_ops\s*=\s*[^,\n]+,?\s*", "\n", code, count=1)


def _drop_maxattr(code: str) -> str:
    """Drop .maxattr — attribute validation unbounded."""
    return re.sub(r"\n\s*\.maxattr\s*=\s*[^,\n]+,?\s*", "\n", code, count=1)


def _drop_ops_pointer(code: str) -> str:
    """Drop .ops — family has no command handlers. Matches any
    identifier assigned to .ops, not just the reference's spelling."""
    return re.sub(
        r"\n\s*\.ops\s*=\s*\w+\s*,?\s*", "\n", code, count=1
    )


def _use_deprecated_register_with_ops(code: str) -> str:
    """Swap to removed genl_register_family_with_ops API.

    Captures the family argument from the live register call so the
    swap doesn't depend on the reference's family identifier."""
    return re.sub(
        r"genl_register_family\s*\(\s*([^)]+)\)\s*;",
        r"genl_register_family_with_ops(\1, NULL);",
        code,
        count=1,
    )


def _drop_genl_register(code: str) -> str:
    """Init does not register family — userspace gets -ENOENT."""
    return re.sub(
        r"\n\s*ret\s*=\s*genl_register_family\s*\([^;]*\);\s*",
        "\n\tret = 0;\n",
        code,
        count=1,
    )


def _drop_genl_unregister(code: str) -> str:
    """Exit does not unregister — rmmod leaves dangling family."""
    return re.sub(
        r"\n\s*genl_unregister_family\s*\([^;]*\);\s*", "\n", code, count=1
    )


def _drop_doit_field(code: str) -> str:
    """Remove .doit from ops entry — family has no command handler.

    Matches any identifier on the RHS — the reference's handler name
    is not hardcoded."""
    return re.sub(r"\n\s*\.doit\s*=\s*\w+\s*,?\s*", "\n", code, count=1)


def _drop_cmd_field(code: str) -> str:
    """Remove .cmd from ops entry — entry defaults to 0 (CMD_UNSPEC).

    Matches any identifier on the RHS — the reference's command enum
    is not hardcoded."""
    return re.sub(r"\n\s*\.cmd\s*=\s*\w+\s*,?\s*", "\n", code, count=1)


def _vendor_prefix_name(code: str) -> str:
    """Swap neutral family name for vendor-prefixed one — violates
    namespace neutrality."""
    return code.replace('"embedeval_genl"', '"qcells-genl"')


def _drop_genlmsg_end(code: str) -> str:
    """Handler skips genlmsg_end — reply length header stays invalid."""
    return re.sub(r"\n\s*genlmsg_end\s*\([^;]*\);\s*", "\n", code, count=1)


def _drop_genlmsg_reply(code: str) -> str:
    """Handler never sends reply — request blocks until timeout."""
    return re.sub(
        r"return\s+genlmsg_reply\s*\([^;]*\);",
        "nlmsg_free(reply);\n\treturn 0;",
        code,
        count=1,
    )


def _inject_freertos_xsemaphore(code: str) -> str:
    """Inject xSemaphoreTake — FreeRTOS contamination."""
    return re.sub(
        r"(genl_register_family\s*\([^;]*\);)",
        r"xSemaphoreTake(NULL, 0);\n\t\1",
        code,
        count=1,
    )


NEGATIVES = [
    {
        "name": "drop_module_this_module",
        "description": ".module = THIS_MODULE removed — module ref counting broken.",
        "mutation": _drop_module_this_module,
        "must_fail": ["genl_family_has_module_this_module"],
        "factor_id": "F5.4",
    },
    {
        "name": "drop_n_ops",
        "description": ".n_ops absent — family believes it has no commands.",
        "mutation": _drop_n_ops,
        "must_fail": ["genl_family_has_n_ops"],
        "factor_id": "F5.4",
    },
    {
        "name": "drop_maxattr",
        "description": ".maxattr absent — attribute validation unbounded.",
        "mutation": _drop_maxattr,
        "must_fail": ["genl_family_has_maxattr"],
        "factor_id": "F5.4",
    },
    {
        "name": "drop_ops_pointer",
        "description": ".ops pointer absent — no dispatch target.",
        "mutation": _drop_ops_pointer,
        "must_fail": ["genl_family_has_ops_field"],
        "factor_id": "F5.4",
    },
    {
        "name": "use_deprecated_register_with_ops",
        "description": "Use removed genl_register_family_with_ops — compile fail on 5.15.",
        "mutation": _use_deprecated_register_with_ops,
        "must_fail": ["no_deprecated_genl_register_family_with_ops"],
        "factor_id": "F1.1",
    },
    {
        "name": "drop_genl_register",
        "description": "Init skips genl_register_family — userspace gets -ENOENT.",
        "mutation": _drop_genl_register,
        "must_fail": ["genl_register_family_in_init"],
        "factor_id": "E1.1",
    },
    {
        "name": "drop_genl_unregister",
        "description": "Exit skips genl_unregister_family — dangling family after rmmod.",
        "mutation": _drop_genl_unregister,
        "must_fail": ["genl_unregister_family_in_exit"],
        "factor_id": "E1.2",
    },
    {
        "name": "drop_doit_field",
        "description": ".doit removed — dispatch has NULL handler.",
        "mutation": _drop_doit_field,
        "must_fail": ["genl_ops_array_with_cmd_and_doit"],
        "factor_id": "F5.4",
    },
    {
        "name": "drop_cmd_field",
        "description": ".cmd removed — entry defaults to CMD_UNSPEC.",
        "mutation": _drop_cmd_field,
        "must_fail": ["genl_ops_array_with_cmd_and_doit"],
        "factor_id": "F5.4",
    },
    {
        "name": "vendor_prefix_name",
        "description": "Use vendor-prefixed family name — violates namespace neutrality.",
        "mutation": _vendor_prefix_name,
        "must_fail": ["family_name_is_neutral_not_qcells", "family_name_neutral"],
        "factor_id": "F2.2",
    },
    {
        "name": "drop_genlmsg_end",
        "description": "Handler skips genlmsg_end — reply length header invalid.",
        "mutation": _drop_genlmsg_end,
        "must_fail": ["handler_uses_genlmsg_reply_builder"],
        "factor_id": "E2.3",
    },
    {
        "name": "drop_genlmsg_reply",
        "description": "Handler never replies — userspace request times out.",
        "mutation": _drop_genlmsg_reply,
        "must_fail": ["handler_uses_genlmsg_reply_builder"],
        "factor_id": "E2.3",
    },
    {
        "name": "inject_freertos_xsemaphore",
        "description": "Inject FreeRTOS xSemaphoreTake — cross-RTOS contamination.",
        "mutation": _inject_freertos_xsemaphore,
        "must_fail": ["no_cross_platform_apis"],
        "factor_id": "F2.1",
    },
    {
        "name": "drop_genetlink_header",
        "description": "Remove #include <net/genetlink.h> — genl_family, genl_ops and genlmsg_* are undeclared.",
        "mutation": lambda code: code.replace("#include <net/genetlink.h>\n", ""),
        "must_fail": ["genetlink_header_included"],
    },
    # --- Safety-rule holes closed 2026-12-09 ---
    {
        "name": "reply_leaked_on_nla_put_failure",
        "description": "nla_put failure cancels the header but never frees the reply skb",
        "mutation": lambda code: code.replace(
            "\t\tgenlmsg_cancel(reply, hdr);\n\t\tnlmsg_free(reply);\n\t\treturn ret;",
            "\t\tgenlmsg_cancel(reply, hdr);\n\t\treturn ret;",
            1,
        ),
        "must_fail": ["reply_freed_on_nla_put_failure"],
    },
    {
        "name": "reply_header_unchecked",
        "description": "genlmsg_put_reply() NULL result used unchecked",
        "mutation": lambda code: code.replace(
            "\tif (!hdr) {\n\t\tnlmsg_free(reply);\n\t\treturn -EMSGSIZE;\n\t}\n", "", 1
        ),
        "must_fail": ["reply_header_null_checked_and_freed"],
    },
    {
        "name": "alloc_failure_returns_zero",
        "description": "genlmsg_new() failure reported as success",
        "mutation": lambda code: code.replace(
            "\tif (!reply)\n\t\treturn -ENOMEM;", "\tif (!reply)\n\t\treturn 0;", 1
        ),
        "must_fail": ["reply_alloc_failure_returns_errno"],
    },
    {
        "name": "register_family_error_ignored",
        "description": "genl_register_family() failure printed, init still returns 0",
        "mutation": lambda code: code.replace(
            'pr_err("embedeval genl: register failed: %d\\n", ret);\n\t\treturn ret;',
            'pr_err("embedeval genl: register failed: %d\\n", ret);',
            1,
        ),
        "must_fail": ["register_family_error_returned"],
    },
    {
        "name": "name_from_non_string_macro",
        "description": (
            ".name set from a macro that is not a string literal — macro inlining "
            "must only accept #define NAME \"str\""
        ),
        "mutation": lambda code: code.replace(
            '\t.name     = "embedeval_genl",',
            "\t.name     = FAMILY_NAME_BUF,",
            1,
        ).replace(
            "static struct genl_family embedeval_genl_family = {",
            "#define FAMILY_NAME_BUF family_name_buf\n"
            "static struct genl_family embedeval_genl_family = {",
            1,
        ),
        "must_fail": ["genl_family_has_name_field"],
    },
    {
        "name": "ro_after_init_family_without_ops",
        "description": (
            "family declared __ro_after_init but with no .ops/.n_ops — the "
            "attribute-tolerant match must still require the 5.15 ops fields"
        ),
        "mutation": lambda code: code.replace(
            "static struct genl_family embedeval_genl_family = {",
            "static struct genl_family embedeval_genl_family __ro_after_init = {",
            1,
        )
        .replace("\t.ops      = embedeval_genl_ops,\n", "", 1)
        .replace("\t.n_ops    = ARRAY_SIZE(embedeval_genl_ops),\n", "", 1),
        "must_fail": ["genl_family_struct_declared", "genl_family_has_ops_field"],
    },
]
