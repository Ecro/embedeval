"""Behavioral checks for storage-013."""

from embedeval.models import CheckDetail
from embedeval.check_utils import (
    has_any_api_call,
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

    return details
