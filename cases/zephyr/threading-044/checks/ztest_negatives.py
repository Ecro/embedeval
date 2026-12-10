"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

_LOCKED_APPEND = (
    "\t\tif (fstore_lock(K_MSEC(FSTORE_LOCK_WAIT_MAX_MS)) != 0) {\n"
    "\t\t\tret = -EAGAIN;\n"
    "\t\t\tcontinue;\n"
    "\t\t}\n"
    "\t\tret = fstore_append(rec, sizeof(rec));\n"
    "\t\tfstore_unlock();\n"
)

NEGATIVES = [
    {
        "name": "append_from_handler",
        "description": "writes the record to flash directly in the evbus handler (ISR context)",
        "mutation": lambda code: code.replace(
            "\tif (k_msgq_put(&alarm_q, &copy, K_NO_WAIT) != 0) {\n",
            "\tif (store_record(&copy) != 0) {\n",
        ),
    },
    {
        "name": "payload_pointer_kept",
        "description": "queues the payload pointer instead of a copy; the publisher reuses its buffer",
        "mutation": lambda code: code.replace(
            "K_MSGQ_DEFINE(alarm_q, sizeof(struct ev_alarm), JOURNAL_DEPTH, 4);",
            "K_MSGQ_DEFINE(alarm_q, sizeof(const struct ev_alarm *), JOURNAL_DEPTH, 4);",
        )
        .replace(
            "\tif (k_msgq_put(&alarm_q, &copy, K_NO_WAIT) != 0) {\n",
            "\tif (k_msgq_put(&alarm_q, &payload, K_NO_WAIT) != 0) {\n",
        )
        .replace(
            "\tstruct ev_alarm a;\n\n\tARG_UNUSED(p1);",
            "\tconst struct ev_alarm *ap;\n\n\tARG_UNUSED(p1);",
        )
        .replace(
            "\t\tk_msgq_get(&alarm_q, &a, K_FOREVER);\n\t\tif (store_record(&a) != 0) {\n",
            "\t\tk_msgq_get(&alarm_q, &ap, K_FOREVER);\n\t\tif (store_record(ap) != 0) {\n",
        ),
    },
    {
        "name": "no_store_lock",
        "description": "appends without taking the shared store lock",
        "mutation": lambda code: code.replace(
            _LOCKED_APPEND, "\t\tret = fstore_append(rec, sizeof(rec));\n"
        ),
    },
    {
        "name": "lock_held_while_waiting",
        "description": "takes the store lock once when the writer thread starts and never releases it",
        "mutation": lambda code: code.replace(
            _LOCKED_APPEND, "\t\tret = fstore_append(rec, sizeof(rec));\n"
        ).replace(
            "\tARG_UNUSED(p3);\n\tfor (;;) {\n",
            "\tARG_UNUSED(p3);\n\tfstore_lock(K_FOREVER);\n\tfor (;;) {\n",
        ),
    },
    {
        "name": "lock_leaked_on_append_error",
        "description": "retries after a failed append without releasing the store lock",
        "mutation": lambda code: code.replace(
            "\t\tret = fstore_append(rec, sizeof(rec));\n"
            "\t\tfstore_unlock();\n"
            "\t\tif (ret == 0) {\n"
            "\t\t\treturn 0;\n"
            "\t\t}\n",
            "\t\tret = fstore_append(rec, sizeof(rec));\n"
            "\t\tif (ret != 0) {\n"
            "\t\t\tcontinue;\n"
            "\t\t}\n"
            "\t\tfstore_unlock();\n"
            "\t\treturn 0;\n",
        ),
    },
    {
        "name": "no_retry",
        "description": "drops a record after the first failed append",
        "mutation": lambda code: code.replace(
            "#define APPEND_ATTEMPTS   3", "#define APPEND_ATTEMPTS   1"
        ),
    },
    {
        "name": "unbounded_retry",
        "description": "retries a failing record until it succeeds instead of giving up after 3",
        "mutation": lambda code: code.replace(
            "attempt < APPEND_ATTEMPTS;", "attempt < 1000;"
        ),
    },
    {
        "name": "retry_by_requeue",
        "description": "puts a failed record back at the tail of the queue (reorders the log)",
        "mutation": lambda code: code.replace(
            "#define APPEND_ATTEMPTS   3", "#define APPEND_ATTEMPTS   1"
        ).replace(
            "\t\tif (store_record(&a) != 0) {\n\t\t\tatomic_inc(&dropped);\n",
            "\t\tif (store_record(&a) != 0 && k_msgq_put(&alarm_q, &a, K_NO_WAIT) != 0) {\n"
            "\t\t\tatomic_inc(&dropped);\n",
        ),
    },
    {
        "name": "queue_too_shallow",
        "description": "buffers only 8 alarms, so a burst of 16 loses some",
        "mutation": lambda code: code.replace(
            "#define JOURNAL_DEPTH     32", "#define JOURNAL_DEPTH     8"
        ),
    },
    {
        "name": "handler_waits_for_space",
        "description": "the handler waits up to 5 ms for queue space instead of K_NO_WAIT",
        "mutation": lambda code: code.replace(
            "k_msgq_put(&alarm_q, &copy, K_NO_WAIT)", "k_msgq_put(&alarm_q, &copy, K_MSEC(5))"
        ),
    },
    {
        "name": "drop_oldest",
        "description": "when the buffer is full, discards the oldest alarm instead of the new one",
        "mutation": lambda code: code.replace(
            "\tif (k_msgq_put(&alarm_q, &copy, K_NO_WAIT) != 0) {\n\t\tatomic_inc(&dropped);\n\t}\n",
            "\tif (k_msgq_put(&alarm_q, &copy, K_NO_WAIT) != 0) {\n"
            "\t\tstruct ev_alarm old;\n\n"
            "\t\tk_msgq_get(&alarm_q, &old, K_NO_WAIT);\n"
            "\t\tk_msgq_put(&alarm_q, &copy, K_NO_WAIT);\n"
            "\t\tatomic_inc(&dropped);\n\t}\n",
        ),
    },
    {
        "name": "write_time_timestamp",
        "description": "stores the time of the flash write instead of the alarm's own ts_ms",
        "mutation": lambda code: code.replace(
            "sys_put_le32(a->ts_ms, &rec[7]);", "sys_put_le32(k_uptime_get_32(), &rec[7]);"
        ),
    },
]
