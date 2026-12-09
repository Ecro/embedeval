"""Static checks for linux-userspace-004 (systemd timer + service pair)."""

from embedeval.check_utils import scoped_contains, strip_systemd_comments
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    # Directives are matched outside ``#`` comments (a comment that says
    # "Persistent= only works with OnCalendar=" is not the directive); the
    # delimiter is itself a comment line, so it is matched on the raw text.
    body = strip_systemd_comments(generated_code)
    for tok, name in [
        ("[Timer]", "timer_section_header"),
        ("[Service]", "service_section_header"),
        ("OnBootSec=", "on_boot_sec_present"),
        ("Persistent=", "persistent_directive_present"),
        ("Unit=", "unit_directive_present"),
        ("Type=", "type_directive_present"),
        ("ExecStart=", "exec_start_present"),
        ("# === vendor-cleanup.service ===", "delimiter_present"),
    ]:
        text = generated_code if tok.startswith("#") else body
        p = scoped_contains(text, tok, scope="raw")
        details.append(
            CheckDetail(
                check_name=name,
                passed=p,
                expected=f"{tok}",
                actual="present" if p else "missing",
                check_type="exact_match",
            )
        )
    return details
