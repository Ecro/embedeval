"""Static checks for linux-userspace-005 (udev USB hotplug rule)."""

import re

from embedeval.check_utils import scoped_contains
from embedeval.models import CheckDetail

# idVendor/idProduct are attributes of the usb_device itself, so with
# SUBSYSTEM=="usb" both ATTR{} (this device) and ATTRS{} (this device or a
# parent) select it. Operators are judged in behavior.py.
_ATTR_KEYS = {
    "idvendor_attr_present": ("ATTR(S){idVendor}", re.compile(r"\bATTRS?\{idVendor\}")),
    "idproduct_attr_present": (
        "ATTR(S){idProduct}",
        re.compile(r"\bATTRS?\{idProduct\}"),
    ),
}


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    for tok, name in [
        ("SUBSYSTEM", "subsystem_directive_present"),
        ("ACTION", "action_directive_present"),
        ("ATTRS{idVendor}", "idvendor_attr_present"),
        ("ATTRS{idProduct}", "idproduct_attr_present"),
        ("TAG", "tag_directive_present"),
        ("SYSTEMD_WANTS", "systemd_wants_env_present"),
    ]:
        if name in _ATTR_KEYS:
            tok, pattern = _ATTR_KEYS[name]
            p = pattern.search(generated_code) is not None
        else:
            p = scoped_contains(generated_code, tok, scope="raw")
        details.append(
            CheckDetail(
                check_name=name,
                passed=p,
                expected=f"{tok} present",
                actual="present" if p else "missing",
                check_type="exact_match",
            )
        )
    return details
