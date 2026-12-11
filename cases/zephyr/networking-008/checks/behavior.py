"""Behavioral checks for MQTT with Last Will and Testament."""

from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, strip_comments
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import strip_string_literals

import re

from embedeval.check_utils import function_bodies
from embedeval.check_utils import ordered_in_call_flow


def _will_field_set_before_connect(code: str, field: str) -> bool:
    """``client.<field> = ...`` runs before mqtt_connect() along the call flow.

    A file-scope designated initializer (``.will_topic = &t`` in a static
    struct) is set before any code runs. Inside functions, each assignment is
    marked with a pseudo call so ordered_in_call_flow() can follow helpers.
    """
    stripped = strip_comments(code)
    assign = re.compile(rf"(?:\.|->)\s*{field}\s*=(?!=)")
    inside = any(assign.search(body) for _n, body in function_bodies(stripped))
    if assign.search(stripped) and not inside:
        return True
    marked = assign.sub(lambda m: m.group(0) + " __embedeval_will_set(),", stripped)
    return ordered_in_call_flow(marked, ["__embedeval_will_set"], ["mqtt_connect"])


def _connect_result_checked(code: str) -> bool:
    """True when mqtt_connect()'s result is tested.

    Accepts a direct test (``if (mqtt_connect(&c) != 0)``, ``if (mqtt_connect(&c))``)
    or ``rc = mqtt_connect(...)`` followed by an if/while/switch on ``rc``
    before ``rc`` is reassigned — any comparison (``< 0``, ``!= 0``, truthiness).
    """
    code = strip_string_literals(strip_comments(code))
    return _result_checked(code, "mqtt_connect", depth=2)


def _result_checked(code: str, callee: str, depth: int) -> bool:
    """``callee``'s result is tested, directly or through a helper that returns it.

    A helper ending in ``return mqtt_connect(&client);`` hands the result to
    its caller, so the helper's own result must then be tested.
    """
    if re.search(rf"\b(?:if|while)\s*\([^;{{]*\b{callee}\s*\(", code):
        return True
    for m in re.finditer(rf"\b(\w+)\s*=\s*{callee}\s*\(", code):
        var = m.group(1)
        rest = code[m.end():]
        reassign = re.search(rf"\b{var}\s*=[^=]", rest)
        window = rest[: reassign.start()] if reassign else rest
        if re.search(rf"\b(?:if|while|switch)\s*\([^;{{]*\b{var}\b", window):
            return True
    if depth > 0:
        for name, body in function_bodies(code):
            if name != "main" and re.search(rf"\breturn\s+{callee}\s*\(", body):
                if _result_checked(code, name, depth - 1):
                    return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate MQTT LWT ordering and completeness."""
    details: list[CheckDetail] = []

    # Check 1: LWT configured BEFORE mqtt_connect (critical ordering)
    # Use comment-stripped code to avoid matching "mqtt_connect" in comments
    stripped = strip_comments(generated_code)
    will_topic_pos = stripped.find("will_topic")
    connect_pos = stripped.find("mqtt_connect")
    will_before_connect = (
        will_topic_pos != -1
        and connect_pos != -1
        and will_topic_pos < connect_pos
    )
    details.append(
        CheckDetail(
            check_name="will_configured_before_connect",
            passed=will_before_connect,
            expected="will_topic configured before mqtt_connect()",
            actual="correct" if will_before_connect else "wrong order — LWT must be set before connecting",
            check_type="constraint",
        )
    )

    # Check 1b: the assignments that hand the will to the client run before
    # mqtt_connect() (a file-offset test is fooled by the struct declarations)
    will_flow = all(
        _will_field_set_before_connect(generated_code, f)
        for f in ("will_topic", "will_message")
    )
    details.append(
        CheckDetail(
            check_name="will_assigned_before_connect_call",
            passed=will_flow,
            expected="client.will_topic / client.will_message assigned before mqtt_connect() runs",
            actual="correct" if will_flow else "will assigned after mqtt_connect() (CONNECT already sent without it)",
            check_type="constraint",
        )
    )

    # Check 2: Will topic is not empty (non-trivial string)
    has_nonempty_will_topic = (
        scoped_contains(generated_code, '"devices/', scope='code_only')
        or scoped_contains(generated_code, '"status"', scope='code_only')
        or scoped_contains(generated_code, 'WILL_TOPIC', scope='code_only')
    )
    details.append(
        CheckDetail(
            check_name="will_topic_not_empty",
            passed=has_nonempty_will_topic,
            expected="Will topic is a non-empty string",
            actual="present" if has_nonempty_will_topic else "missing or empty will topic",
            check_type="constraint",
        )
    )

    # Check 3: MQTT_EVT_CONNACK handled in event callback
    has_connack = scoped_contains(generated_code, 'MQTT_EVT_CONNACK', scope='code_only')
    details.append(
        CheckDetail(
            check_name="connack_handled",
            passed=has_connack,
            expected="MQTT_EVT_CONNACK event handled",
            actual="present" if has_connack else "missing",
            check_type="exact_match",
        )
    )

    # Check 4: MQTT_EVT_DISCONNECT handled
    has_disconnect = scoped_contains(generated_code, 'MQTT_EVT_DISCONNECT', scope='code_only')
    details.append(
        CheckDetail(
            check_name="disconnect_handled",
            passed=has_disconnect,
            expected="MQTT_EVT_DISCONNECT event handled",
            actual="present" if has_disconnect else "missing",
            check_type="exact_match",
        )
    )

    # Check 5: mqtt_input and mqtt_live in main loop
    has_input = scoped_contains(generated_code, 'mqtt_input', scope='code_only')
    has_live = scoped_contains(generated_code, 'mqtt_live', scope='code_only')
    details.append(
        CheckDetail(
            check_name="protocol_loop",
            passed=has_input and has_live,
            expected="mqtt_input() and mqtt_live() called in main loop",
            actual=f"input={has_input}, live={has_live}",
            check_type="constraint",
        )
    )

    # Check 6: Error handling on mqtt_connect
    has_conn_err = _connect_result_checked(generated_code)
    details.append(
        CheckDetail(
            check_name="connect_error_handling",
            passed=has_conn_err,
            expected="Error check on mqtt_connect return value",
            actual="present" if has_conn_err else "missing — connect errors ignored",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
