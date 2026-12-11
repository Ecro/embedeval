"""Negative tests for MQTT client.

Reference: cases/networking-001/reference/main.c
Checks:    cases/networking-001/checks/behavior.py

The reference:
  - calls mqtt_connect() then enters a loop calling mqtt_input() + mqtt_live()
  - handles MQTT_EVT_CONNACK in the event callback

Mutation strategy
-----------------
* no_protocol_loop : removes mqtt_input and mqtt_live calls.
  The check protocol_loop requires both present — will fail.

* no_connack_handler : removes the MQTT_EVT_CONNACK case from the switch.
  The check handles_connack looks for "MQTT_EVT_CONNACK" — will fail.
"""


def _remove_lines(code: str, pattern: str) -> str:
    return "\n".join(line for line in code.splitlines() if pattern not in line)


NEGATIVES = [
    {
        "name": "no_protocol_loop",
        "description": (
            "mqtt_input() and mqtt_live() removed from main loop — MQTT "
            "protocol processing stalls; no keepalive, no incoming events"
        ),
        "mutation": lambda code: _remove_lines(
            _remove_lines(code, "mqtt_input"), "mqtt_live"
        ),
        "must_fail": ["protocol_loop"],
    },
    {
        "name": "no_connack_handler",
        "description": (
            "MQTT_EVT_CONNACK case removed from event handler — broker "
            "acknowledgement is silently ignored and connected flag never set"
        ),
        "mutation": lambda code: _remove_lines(code, "MQTT_EVT_CONNACK"),
        "must_fail": ["handles_connack"],
    },
    {
        "name": 'connack_no_flag',
        "description": 'Safety rule (seeded-bug audit 2026-12): CONNACK handler prints but never sets the connected flag',
        "mutation": lambda code: code.replace(
            'printk("Connected\\n");\n\t\t\tconnected = true;',
            'printk("Connected\\n");',
            1,
        ),
        "must_fail": ['connack_sets_connected_flag'],
    },
    {
        "name": 'disconnect_no_clear',
        "description": 'Safety rule (seeded-bug audit 2026-12): DISCONNECT handler leaves the connected flag set',
        "mutation": lambda code: code.replace(
            'printk("Disconnected\\n");\n\t\tconnected = false;',
            'printk("Disconnected\\n");',
            1,
        ),
        "must_fail": ['disconnect_clears_connected_flag'],
    },
    {
        "name": 'connect_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): mqtt_connect() result ignored',
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("MQTT connect failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n',
            '',
            1,
        ),
        "must_fail": ['mqtt_connect_result_checked'],
    },
    {
        "name": 'publish_before_connack',
        "description": 'Safety rule (seeded-bug audit 2026-12): publishes on every loop pass regardless of connection state',
        "mutation": lambda code: code.replace(
            '\t\tif (connected) {\n\t\t\tret = publish',
            '\t\tif (true) {\n\t\t\tret = publish',
            1,
        ),
        "must_fail": ['publish_gated_on_connected_flag'],
    },
    {
        "name": 'publish_unchecked',
        "description": 'Safety rule (seeded-bug audit 2026-12): publish error ignored',
        "mutation": lambda code: code.replace(
            'ret = publish(&client, "test/topic", "hello");\n\t\t\tif (ret < 0) {\n\t\t\t\tprintk("Publish failed: %d\\n", ret);\n\t\t\t}',
            '(void)publish(&client, "test/topic", "hello");',
            1,
        ),
        "must_fail": ['mqtt_publish_result_checked'],
    },
    {
        "name": 'input_error_ignored',
        "description": 'Safety rule (seeded-bug audit 2026-12): mqtt_input() error printed but the loop keeps spinning',
        "mutation": lambda code: code.replace(
            'printk("MQTT input error: %d\\n", ret);\n\t\t\tbreak;',
            'printk("MQTT input error: %d\\n", ret);',
            1,
        ),
        "must_fail": ['mqtt_input_error_stops_loop'],
    },
    {
        "name": "port_host_byte_order",
        "description": (
            "sin_port assigned in host byte order; sys_cpu_to_be16 named only in a "
            "comment — the byte-order helper exemption must not accept comments"
        ),
        "mutation": lambda code: code.replace(
            "broker.sin_port = htons(1883);",
            "broker.sin_port = 1883; /* sys_cpu_to_be16() not needed */",
            1,
        ),
        "must_fail": ["port_byte_order"],
    },
]
