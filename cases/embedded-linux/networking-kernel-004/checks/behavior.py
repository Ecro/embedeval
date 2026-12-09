"""Behavioral checks for networking-kernel-004 (generic netlink family).

Validates:
  - struct genl_family declared with the 5.15 form (.ops / .n_ops /
    .maxattr / .module = THIS_MODULE).
  - genl_register_family called from init; genl_unregister_family
    called from exit.
  - struct genl_ops array declared with at least .cmd + .doit.
  - Deprecated genl_register_family_with_ops NOT used.
  - Handler exercises genlmsg_new / genlmsg_put_reply / genlmsg_end /
    genlmsg_reply.
"""

import re

from embedeval.check_utils import (
    check_no_cross_platform_apis,
    extract_function_body,
    extract_module_exit_body,
    extract_module_init_body,
    has_api_call,
    has_genl_family_struct,
    strip_comments,
)
from embedeval.models import CheckDetail


_FREE_RE = r"\b(?:nlmsg_free|kfree_skb|consume_skb)\s*\("


def _if_statement_after(body: str, if_start: int) -> str:
    """The statement or ``{...}`` block governed by the ``if`` at if_start."""
    i = body.index("(", if_start) + 1
    depth = 1
    while i < len(body) and depth:
        depth += {"(": 1, ")": -1}.get(body[i], 0)
        i += 1
    rest = body[i:].lstrip()
    if rest.startswith("{"):
        depth = 0
        for j, ch in enumerate(rest):
            depth += {"{": 1, "}": -1}.get(ch, 0)
            if depth == 0:
                return rest[: j + 1]
        return rest
    return rest.split(";", 1)[0] + ";"


def _failure_path(body: str, stmt: str) -> str:
    """stmt plus, when it jumps to a label, the code from that label up to
    and including the next return."""
    m = re.search(r"\bgoto\s+(\w+)", stmt)
    if not m:
        return stmt
    lab = re.search(rf"^\s*{re.escape(m.group(1))}\s*:", body, re.M)
    if not lab:
        return stmt
    tail = body[lab.end():]
    r = re.search(r"\breturn\b[^;]*;", tail)
    return stmt + "\n" + (tail[: r.end()] if r else tail)


def _guard_on(body: str, cond_re: str) -> str | None:
    """Failure path of the first ``if (...)`` whose condition matches cond_re."""
    m = re.search(rf"\bif\s*\(\s*(?:unlikely\s*\(\s*)?(?:{cond_re})", body)
    if not m:
        return None
    return _failure_path(body, _if_statement_after(body, m.start()))


def _null_guard(body: str, var: str) -> str | None:
    v = re.escape(var)
    return _guard_on(body, rf"!\s*{v}\b|{v}\s*==\s*NULL\b|NULL\s*==\s*{v}\b")


def _handler_body(code: str) -> str:
    m = re.search(r"\.doit\s*=\s*(\w+)", code)
    if m:
        b = extract_function_body(code, m.group(1))
        if b:
            return b
    m = re.search(
        r"\bint\s+(\w+)\s*\(\s*struct\s+sk_buff\s*\*\s*\w+\s*,\s*struct\s+genl_info\s*\*",
        code,
    )
    return (extract_function_body(code, m.group(1)) or "") if m else ""


def _returns_error(path: str | None) -> bool:
    if path is None:
        return False
    if re.search(r"\breturn\s+\(?\s*0\s*\)?\s*;", path):
        return False
    return bool(re.search(r"\breturn\s+[^;]+;", path))


def _register_error_propagated(init_body: str) -> bool:
    if re.search(r"\breturn\s+genl_register_family\s*\(", init_body):
        return True
    m = re.search(r"\b(\w+)\s*=\s*genl_register_family\s*\(", init_body)
    if not m:
        m2 = re.search(r"\bif\s*\(\s*[^;{]*genl_register_family\s*\(", init_body)
        if not m2:
            return False
        return bool(re.search(r"\breturn\s+-\s*E\w+|\bgoto\s+\w+|\breturn\s+[a-z_]\w*\s*;", init_body[m2.end():]))
    tail = init_body[m.end():]
    v = re.escape(m.group(1))
    return bool(
        re.search(rf"\breturn\s+\(?\s*{v}\b", tail)
        or re.search(r"\breturn\s+-\s*E\w+", tail)
        or re.search(r"\bgoto\s+\w+", tail)
    )


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    stripped = strip_comments(generated_code)
    init_body = extract_module_init_body(generated_code) or ""
    exit_body = extract_module_exit_body(generated_code) or ""

    # 1. struct genl_family declared in the 5.15 form.
    has_family = has_genl_family_struct(generated_code)
    details.append(
        CheckDetail(
            check_name="genl_family_struct_declared",
            passed=has_family,
            expected="struct genl_family with .ops / .n_ops / .small_ops",
            actual="present" if has_family else "missing",
            check_type="constraint",
        )
    )

    # Scope the per-field membership checks (2..6, 13) to the
    # genl_family initializer body so a separate genl_ops array with
    # similarly-named fields can't satisfy them spuriously.
    fam_init_m = re.search(
        r"\bstruct\s+genl_family\s+\w+\s*=\s*\{([^}]*)\}",
        stripped,
        flags=re.DOTALL,
    )
    fam_body = fam_init_m.group(1) if fam_init_m else ""

    # 2. .name field populated.
    has_name = bool(re.search(r"\.name\s*=\s*\"[^\"]+\"", fam_body))
    details.append(
        CheckDetail(
            check_name="genl_family_has_name_field",
            passed=has_name,
            expected=".name = \"<string>\"",
            actual="present" if has_name else "missing",
            check_type="constraint",
        )
    )

    # 3. .module = THIS_MODULE.
    has_this_module = bool(re.search(r"\.module\s*=\s*THIS_MODULE\b", fam_body))
    details.append(
        CheckDetail(
            check_name="genl_family_has_module_this_module",
            passed=has_this_module,
            expected=".module = THIS_MODULE",
            actual="present" if has_this_module else "missing",
            check_type="constraint",
        )
    )

    # 4. .ops pointer set.
    has_ops = bool(re.search(r"\.ops\s*=\s*\w+", fam_body))
    details.append(
        CheckDetail(
            check_name="genl_family_has_ops_field",
            passed=has_ops,
            expected=".ops = <array>",
            actual="present" if has_ops else "missing",
            check_type="constraint",
        )
    )

    # 5. .n_ops field set.
    has_n_ops = bool(re.search(r"\.n_ops\s*=\s*\w+", fam_body))
    details.append(
        CheckDetail(
            check_name="genl_family_has_n_ops",
            passed=has_n_ops,
            expected=".n_ops = ARRAY_SIZE(ops)",
            actual="present" if has_n_ops else "missing",
            check_type="constraint",
        )
    )

    # 6. .maxattr field set.
    has_maxattr = bool(re.search(r"\.maxattr\s*=\s*\w+", fam_body))
    details.append(
        CheckDetail(
            check_name="genl_family_has_maxattr",
            passed=has_maxattr,
            expected=".maxattr = <MAX>",
            actual="present" if has_maxattr else "missing",
            check_type="constraint",
        )
    )

    # 7. struct genl_ops array declared with .cmd and .doit.
    has_ops_array = bool(
        re.search(
            r"\bstruct\s+genl_ops\s+\w+\s*\[\s*\][^{]*\{",
            stripped,
        )
    )
    has_cmd = bool(re.search(r"\.cmd\s*=\s*\w+", stripped))
    has_doit = bool(re.search(r"\.doit\s*=\s*\w+", stripped))
    details.append(
        CheckDetail(
            check_name="genl_ops_array_with_cmd_and_doit",
            passed=has_ops_array and has_cmd and has_doit,
            expected="static const struct genl_ops arr[] = { { .cmd=..., .doit=... } }",
            actual=(
                f"array={has_ops_array}, cmd={has_cmd}, doit={has_doit}"
            ),
            check_type="constraint",
        )
    )

    # 8. genl_register_family called from init.
    register_in_init = has_api_call(init_body, "genl_register_family")
    details.append(
        CheckDetail(
            check_name="genl_register_family_in_init",
            passed=register_in_init,
            expected="genl_register_family(&family) in init",
            actual="present" if register_in_init else "missing",
            check_type="constraint",
        )
    )

    # 9. genl_unregister_family called from exit.
    unregister_in_exit = has_api_call(exit_body, "genl_unregister_family")
    details.append(
        CheckDetail(
            check_name="genl_unregister_family_in_exit",
            passed=unregister_in_exit,
            expected="genl_unregister_family(&family) in exit",
            actual="present" if unregister_in_exit else "missing",
            check_type="constraint",
        )
    )

    # 9b. Handler error paths (prompt: "Returns 0 on success or a negative
    # errno on failure"): reply allocation failure returns an error;
    # header NULL-checked with the reply freed; nla_put failure frees the
    # reply. goto-cleanup styles are followed to their label.
    handler = _handler_body(stripped)
    alloc_m = re.search(r"(\w+)\s*=\s*(?:genlmsg_new|nlmsg_new)\s*\(", handler)
    alloc_path = _null_guard(handler, alloc_m.group(1)) if alloc_m else None
    details.append(
        CheckDetail(
            check_name="reply_alloc_failure_returns_errno",
            passed=_returns_error(alloc_path),
            expected="if (!reply) return -ENOMEM;",
            actual="ok" if _returns_error(alloc_path) else f"failure path: {alloc_path!r}",
            check_type="constraint",
        )
    )
    hdr_m = re.search(r"(\w+)\s*=\s*genlmsg_put(?:_reply)?\s*\(", handler)
    hdr_path = _null_guard(handler, hdr_m.group(1)) if hdr_m else None
    hdr_ok = hdr_path is not None and bool(re.search(_FREE_RE, hdr_path)) and _returns_error(hdr_path)
    details.append(
        CheckDetail(
            check_name="reply_header_null_checked_and_freed",
            passed=hdr_ok,
            expected="if (!hdr) { nlmsg_free(reply); return -EMSGSIZE; }",
            actual="ok" if hdr_ok else f"failure path: {hdr_path!r}",
            check_type="constraint",
        )
    )
    put_var = re.search(r"(\w+)\s*=\s*nla_put\w*\s*\(", handler)
    if put_var:
        v = re.escape(put_var.group(1))
        put_path = _guard_on(handler[put_var.start():], rf"{v}\b|{v}\s*(?:<|!=)\s*0")
    else:
        put_path = _guard_on(handler, r"nla_put\w*\s*\(")
    put_ok = put_path is not None and bool(re.search(_FREE_RE, put_path)) and _returns_error(put_path)
    details.append(
        CheckDetail(
            check_name="reply_freed_on_nla_put_failure",
            passed=put_ok,
            expected="nla_put failure: genlmsg_cancel + nlmsg_free(reply), return errno",
            actual="ok" if put_ok else f"failure path: {put_path!r}",
            check_type="constraint",
        )
    )

    # 9c. genl_register_family() failure propagated from init.
    reg_ok = _register_error_propagated(strip_comments(init_body))
    details.append(
        CheckDetail(
            check_name="register_family_error_returned",
            passed=reg_ok,
            expected="init returns genl_register_family()'s error",
            actual="ok" if reg_ok else "registration error ignored",
            check_type="constraint",
        )
    )

    # 10. Deprecated API NOT used.
    has_deprecated = bool(
        re.search(r"\bgenl_register_family_with_ops\s*\(", stripped)
    )
    details.append(
        CheckDetail(
            check_name="no_deprecated_genl_register_family_with_ops",
            passed=not has_deprecated,
            expected="genl_register_family_with_ops absent (removed in 4.10)",
            actual="clean" if not has_deprecated else "deprecated API used",
            check_type="constraint",
        )
    )

    # 11. Handler uses the genlmsg_* reply builder family.
    handler_builds_reply = all(
        re.search(rf"\b{api}\s*\(", stripped)
        for api in ("genlmsg_new", "genlmsg_end", "genlmsg_reply")
    )
    details.append(
        CheckDetail(
            check_name="handler_uses_genlmsg_reply_builder",
            passed=handler_builds_reply,
            expected="genlmsg_new + genlmsg_end + genlmsg_reply all present",
            actual="present" if handler_builds_reply else "missing one or more",
            check_type="constraint",
        )
    )

    # 12. Neutral family name — no vendor prefix.
    has_qcells = bool(re.search(r"\"qcells", stripped, flags=re.IGNORECASE))
    details.append(
        CheckDetail(
            check_name="family_name_is_neutral_not_qcells",
            passed=not has_qcells,
            expected="family name free of vendor prefix (qcells / nxp / imx)",
            actual="clean" if not has_qcells else "vendor prefix present",
            check_type="constraint",
        )
    )

    # 12b. NLA policy array bound to the family — enables kernel-side
    # attribute-type validation. Without a policy array, maxattr alone
    # does not prevent malformed payloads. The check also scopes to
    # the genl_family initializer so an unrelated policy array in the
    # file does not count.
    has_policy = bool(re.search(r"\.policy\s*=\s*\w+", fam_body))
    has_policy_decl = bool(
        re.search(
            r"\bstruct\s+nla_policy\s+\w+\s*\[[^\]]*\]\s*=\s*\{",
            stripped,
        )
    )
    details.append(
        CheckDetail(
            check_name="genl_family_has_policy_array",
            passed=has_policy and has_policy_decl,
            expected=".policy = <nla_policy[]> declared + bound to family",
            actual=(
                "bound"
                if has_policy and has_policy_decl
                else "missing policy declaration or .policy field"
            ),
            check_type="constraint",
        )
    )

    # 13. No cross-platform APIs.
    cross_plat = check_no_cross_platform_apis(
        generated_code, skip_platforms=["Linux_Userspace", "POSIX"]
    )
    details.append(
        CheckDetail(
            check_name="no_cross_platform_apis",
            passed=len(cross_plat) == 0,
            expected="No FreeRTOS / Zephyr / Arduino / STM32 HAL APIs",
            actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
            check_type="constraint",
        )
    )

    return details
