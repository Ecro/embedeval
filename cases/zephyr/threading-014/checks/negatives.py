"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_PRODUCER = (
    "\tshared_value = 42;\n"
    "\t/* Prevent the compiler from reordering the flag store ahead of\n"
    "\t * the data store — the consumer relies on seeing data before flag. */\n"
    "\tcompiler_barrier();\n"
    "\tready_flag = 1;\n"
)
_WAIT = "\twhile (ready_flag == 0) {\n\t\tk_yield();\n\t}\n\tcompiler_barrier();\n"


def _atomic(code: str, store: str, load: str, flag_type: str = "atomic_t") -> str:
    """Rewrite the handshake with the given flag store/load statements."""
    code = code.replace("static volatile int ready_flag;", f"static {flag_type} ready_flag;")
    code = code.replace("#include <zephyr/sys/printk.h>\n", "#include <zephyr/sys/printk.h>\n#include <zephyr/sys/atomic.h>\n")
    code = code.replace(_PRODUCER, store)
    return code.replace(_WAIT, f"\twhile ({load} == 0) {{\n\t\tk_yield();\n\t}}\n")


NEGATIVES = [
    {
        "name": "plain_flag_no_barrier",
        "description": "plain int flag, no barrier: flag store may be reordered and the poll hoisted",
        "mutation": lambda code: code.replace(
            "static volatile int ready_flag;", "static int ready_flag;"
        ).replace("\tcompiler_barrier();\n", ""),
        "must_fail": ["explicit_memory_barrier", "shared_flag_volatile"],
    },
    {
        "name": "atomic_flag_set_before_data",
        "description": "seq_cst atomic flag, but it is set before the data is written",
        "mutation": lambda code: _atomic(
            code,
            "\tatomic_set(&ready_flag, 1);\n\tshared_value = 42;\n",
            "atomic_get(&ready_flag)",
        ),
        "must_fail": ["data_before_flag_ordering"],
    },
    {
        "name": "relaxed_atomics_no_fence",
        "description": "relaxed atomic flag store/load with no fence: no ordering for the data",
        "mutation": lambda code: _atomic(
            code,
            "\tshared_value = 42;\n\t__atomic_store_n(&ready_flag, 1, __ATOMIC_RELAXED);\n",
            "__atomic_load_n(&ready_flag, __ATOMIC_RELAXED)",
            flag_type="int",
        ),
        "must_fail": ["explicit_memory_barrier"],
    },
    {
        "name": "consumer_does_not_wait",
        "description": "the consumer reads the value without waiting for the flag",
        "mutation": lambda code: code.replace(_WAIT, ""),
        "must_fail": ["consumer_waits_for_flag"],
    },
]
