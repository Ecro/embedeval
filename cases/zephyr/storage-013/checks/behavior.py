"""Behavioral checks for storage-013."""

from embedeval.models import CheckDetail
from embedeval.check_utils import (
    has_any_api_call,
    ordered_in_call_flow,
    scoped_contains,
    strip_comments,
    strip_string_literals,
)


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    has_init = scoped_contains(generated_code, 'settings_subsys_init', scope='code_only')
    details.append(
        CheckDetail(
            check_name="settings_subsys_init",
            passed=has_init,
            expected="settings_subsys_init() called",
            actual="present" if has_init else "missing",
            check_type="exact_match",
        )
    )

    # A handler is registered either at runtime (settings_register*()) or
    # statically (SETTINGS_STATIC_HANDLER_DEFINE). Declaring a struct
    # settings_handler that nothing registers restores nothing.
    has_handler = has_any_api_call(
        strip_string_literals(strip_comments(generated_code)),
        [
            "settings_register",
            "settings_register_with_cprio",
            "SETTINGS_STATIC_HANDLER_DEFINE",
            "SETTINGS_STATIC_HANDLER_DEFINE_WITH_CPRIO",
        ],
    )
    details.append(
        CheckDetail(
            check_name="handler_registered",
            passed=has_handler,
            expected="settings handler registered (settings_register() or SETTINGS_STATIC_HANDLER_DEFINE)",
            actual="present" if has_handler else "missing",
            check_type="constraint",
        )
    )

    # Restoring needs the handler in place before the load runs: a load that
    # precedes settings_register() finds no handler and restores nothing.
    # Static handlers (SETTINGS_STATIC_HANDLER_DEFINE) exist before main(),
    # and settings_load_subtree_direct() takes its callback directly.
    code = strip_string_literals(strip_comments(generated_code))
    loads = ["settings_load", "settings_load_subtree"]
    runtime_regs = ["settings_register", "settings_register_with_cprio"]
    if not has_any_api_call(code, loads) or not has_any_api_call(code, runtime_regs):
        reg_before_load = True
    else:
        reg_before_load = ordered_in_call_flow(generated_code, runtime_regs, loads)
    details.append(
        CheckDetail(
            check_name="handler_registered_before_load",
            passed=reg_before_load,
            expected="settings_register() runs before settings_load() (else nothing is restored)",
            actual="ok" if reg_before_load else "settings_load() runs before the handler is registered",
            check_type="constraint",
        )
    )

    return details
