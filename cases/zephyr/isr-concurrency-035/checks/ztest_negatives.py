"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

ISR_MARKER_LOGIC = """	uint32_t need = (pending_lost != 0u) ? 2u : 1u;

	if (free_slots < need) {
		pending_lost++;
		return;
	}
	if (pending_lost != 0u) {
		ring[h % RING_LEN] = GAP_FLAG | pending_lost;
		h++;
		pending_lost = 0u;
	}
"""

ISR_COUNTER_LOGIC = """	if (free_slots < 1u) {
		atomic_inc(&lost_cnt);
		return;
	}
"""

DRAIN_EMPTY = """			if (t == h) {
				break;
			}
"""


def _lost_counter(code: str, report: str) -> str:
    code = code.replace(
        "static uint32_t pending_lost; /* ISR only */",
        "static uint32_t pending_lost; /* ISR only */\nstatic atomic_t lost_cnt;",
    ).replace(ISR_MARKER_LOGIC, ISR_COUNTER_LOGIC)
    if report == "when_empty":
        return code.replace(
            DRAIN_EMPTY,
            "\t\t\tif (t == h) {\n\t\t\t\tuint32_t l = (uint32_t)atomic_clear(&lost_cnt);\n\n"
            "\t\t\t\tif (l != 0u) {\n\t\t\t\t\tdsp_gap(l);\n\t\t\t\t}\n\t\t\t\tbreak;\n\t\t\t}\n",
        )
    return code.replace(
        DRAIN_EMPTY,
        "\t\t\t{\n\t\t\t\tuint32_t l = (uint32_t)atomic_clear(&lost_cnt);\n\n"
        "\t\t\t\tif (l != 0u) {\n\t\t\t\t\tdsp_gap(l);\n\t\t\t\t}\n\t\t\t}\n" + DRAIN_EMPTY,
    )


NEGATIVES = [
    {
        "name": "buffer_shorter_than_hold_off",
        "description": "256-sample ring (12.8 ms): a 20 ms hold-off loses samples",
        "mutation": lambda code: code.replace(
            "#define RING_LEN   1024u /* power of two */", "#define RING_LEN   256u"
        ),
    },
    {
        "name": "lost_counter_reported_before_buffered_samples",
        "description": "a global lost counter reported before the samples still buffered "
        "(which precede the gap)",
        "mutation": lambda code: _lost_counter(code, "before"),
    },
    {
        "name": "lost_counter_reported_when_ring_empty",
        "description": "a global lost counter reported once the ring is drained: samples "
        "stored after the loss but drained before the report end up before the gap",
        "mutation": lambda code: _lost_counter(code, "when_empty"),
    },
    {
        "name": "overwrite_unread_when_full",
        "description": "the ISR stores without checking for space, overwriting unread "
        "samples",
        "mutation": lambda code: code.replace(
            "\tif (free_slots < need) {\n\t\tpending_lost++;",
            "\tif (free_slots < need && false) {\n\t\tpending_lost++;",
        ),
    },
    {
        "name": "silent_drop_without_gap",
        "description": "samples dropped on overflow are never reported with dsp_gap(); "
        "the catch-up check only covers samples before the settle mark, so the "
        "order check must catch the silent loss",
        "mutation": lambda code: code.replace(
            "\tif (pending_lost != 0u) {\n"
            "\t\tring[h % RING_LEN] = GAP_FLAG | pending_lost;\n"
            "\t\th++;\n"
            "\t\tpending_lost = 0u;\n"
            "\t}\n",
            "\tpending_lost = 0u;\n",
            1,
        ),
    },
    {
        "name": "thread_stops_after_first_batch",
        "description": "the processing thread returns after its first wake-up, so "
        "samples produced before a catch-up never reach the library",
        "mutation": lambda code: code.replace(
            "k_sem_take(&data_sem, K_FOREVER);",
            "k_sem_take(&data_sem, K_FOREVER);\n\t\tstatic int once;\n"
            "\t\tif (once++) {\n\t\t\treturn;\n\t\t}",
            1,
        ),
    },
]
