"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_PUT = "\tk_msgq_put(&sensor_msgq, &msg, K_NO_WAIT);\n"


def _no_struct(code: str) -> str:
    """Queue a bare uint32_t instead of a message struct."""
    return (
        code.replace("struct sensor_msg {\n\tuint32_t sensor_val;\n};\n", "")
        .replace("{\n\t\t.sensor_val = isr_counter++,\n\t}", "isr_counter++")
        .replace("msg.sensor_val", "msg")
        .replace("struct sensor_msg", "uint32_t")
    )


NEGATIVES = [
    {
        "name": "isr_sleeps",
        "description": "the ISR sleeps after queueing (blocking call in interrupt context)",
        "mutation": lambda code: code.replace(_PUT, _PUT + "\tk_msleep(1);\n"),
        "must_fail": ["no_forbidden_apis_in_isr"],
    },
    {
        "name": "isr_put_blocks_forever",
        "description": "the ISR waits forever for queue space",
        "mutation": lambda code: code.replace(
            _PUT, "\tk_msgq_put(&sensor_msgq, &msg, K_FOREVER);\n"
        ),
        "must_fail": ["msgq_put_no_wait_in_isr"],
    },
    {
        "name": "isr_purges_full_queue",
        "description": "on a full queue the ISR purges every buffered message to fit the new one",
        "mutation": lambda code: code.replace(
            _PUT,
            "\tif (k_msgq_put(&sensor_msgq, &msg, K_NO_WAIT) != 0) {\n"
            "\t\tk_msgq_purge(&sensor_msgq);\n"
            "\t\t(void)k_msgq_put(&sensor_msgq, &msg, K_NO_WAIT);\n"
            "\t}\n",
        ),
        "must_fail": ["isr_does_not_purge_queue"],
    },
    {
        "name": "no_message_struct",
        "description": "a bare integer is queued; no message struct is defined",
        "mutation": _no_struct,
        "must_fail": ["message_struct_defined"],
    },
]
