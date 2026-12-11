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
        "name": "connect_helper_result_ignored",
        "description": "a helper returns mqtt_connect()'s result; main() drops it",
        "mutation": lambda code: _CONNECT_CHECKED.sub("do_connect();\n", code).replace(
            "int main(void)\n",
            "static int do_connect(void)\n{\n\treturn mqtt_connect(&client);\n}\n\n"
            "int main(void)\n",
            1,
        ),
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
    {
        "name": "will_assigned_after_connect",
        "description": "will_topic/will_message/will_retain assigned after mqtt_connect()",
        "mutation": lambda code: (
            lambda c, blk: c.replace(blk, "", 1).replace(
                '\tprintk("MQTT connecting with LWT topic=%s\\n", WILL_TOPIC);\n',
                blk + '\tprintk("MQTT connecting with LWT topic=%s\\n", WILL_TOPIC);\n',
                1,
            )
        )(
            code,
            "\tclient.will_topic = &will_topic;\n\tclient.will_message = &will_message;\n"
            "\tclient.will_retain = 1;\n",
        ),
        "must_fail": ["will_assigned_before_connect_call"],
    },
]
