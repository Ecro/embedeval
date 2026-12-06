"""Static checks for cobot-ros2-001 (ros2_control SystemInterface plugin)."""

import re

from embedeval.check_utils import strip_comments
from embedeval.models import CheckDetail


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []
    code = strip_comments(generated_code)

    has_link = bool(
        re.search(r'#\s*include\s*[<"]cobot_link/cobot_link\.hpp[>"]', code)
    )
    details.append(
        CheckDetail(
            check_name="cobot_link_header_included",
            passed=has_link,
            expected='#include "cobot_link/cobot_link.hpp"',
            actual="present" if has_link else "missing",
            check_type="exact_match",
        )
    )

    subclass = bool(
        re.search(
            r"class\s+CobotSystem\b[^{;]*:\s*public\s+(?:::)?hardware_interface::SystemInterface\b",
            code,
        )
    )
    details.append(
        CheckDetail(
            check_name="systeminterface_subclass",
            passed=subclass,
            expected="class CobotSystem : public hardware_interface::SystemInterface",
            actual="present" if subclass else "missing",
            check_type="exact_match",
        )
    )

    exported = bool(
        re.search(
            r"PLUGINLIB_EXPORT_CLASS\s*\(\s*(?:::)?cobot_hardware::CobotSystem\s*,"
            r"\s*(?:::)?hardware_interface::SystemInterface\s*\)",
            code,
        )
    )
    details.append(
        CheckDetail(
            check_name="pluginlib_export",
            passed=exported,
            expected="PLUGINLIB_EXPORT_CLASS(cobot_hardware::CobotSystem, "
            "hardware_interface::SystemInterface)",
            actual="present" if exported else "missing or wrong class/base",
            check_type="exact_match",
        )
    )

    return details
