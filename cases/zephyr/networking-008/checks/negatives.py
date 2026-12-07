"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

import re

_CONNECT_CHECKED = re.compile(
    r"ret = mqtt_connect\(&client\);\n\tif \(ret < 0\) \{\n[^}]*\}\n"
)

NEGATIVES = [
    {
        "name": "connect_result_ignored",
        "description": "mqtt_connect() is called and its result discarded (other '< 0' tests remain)",
        "mutation": lambda code: _CONNECT_CHECKED.sub("mqtt_connect(&client);\n", code),
        "must_fail": ["connect_error_handling"],
    },
    {
        "name": "connect_result_overwritten",
        "description": "the connect result is overwritten before it is tested",
        "mutation": lambda code: code.replace(
            "ret = mqtt_connect(&client);\n",
            "ret = mqtt_connect(&client);\n\tret = 0;\n",
        ),
        "must_fail": ["connect_error_handling"],
    },
]
