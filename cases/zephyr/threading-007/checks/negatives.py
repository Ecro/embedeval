"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "flag_set_before_init",
        "description": "initialized is published before the resource is filled in: a "
        "fast-path reader can see a half-initialised singleton",
        "mutation": lambda code: code.replace(
            "\t\tresource.value = 0xBEEF;\n\t\tresource.ready = true;\n\t\tinitialized = true;\n",
            "\t\tinitialized = true;\n\t\tresource.value = 0xBEEF;\n\t\tresource.ready = true;\n",
            1,
        ),
        "must_fail": ["flag_published_after_init"],
    },
    {
        "name": "early_return_under_lock",
        "description": "returns from inside the init branch while holding init_mutex",
        "mutation": lambda code: code.replace(
            '\t\tprintk("Resource initialized\\n");\n\t}',
            '\t\tprintk("Resource initialized\\n");\n\t\treturn &resource;\n\t}',
            1,
        ),
        "must_fail": ["no_return_while_locked"],
    },
    {
        "name": "second_thread_skips_getter",
        "description": "thread two reads the resource directly instead of calling get_resource()",
        "mutation": lambda code: code.replace(
            "\tstruct shared_resource *r = get_resource();\n\n\tprintk(\"Thread two",
            "\tstruct shared_resource *r = &resource;\n\n\tprintk(\"Thread two",
            1,
        ),
        "must_fail": ["threads_use_getter"],
    },
]
