"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

from pathlib import Path

ORIGINAL = (Path(__file__).resolve().parent.parent / "context" / "main.c").read_text()

FIXED_LOOP = """		int n;

		while ((n = accel_fifo_level()) >= WATERMARK) {
			for (int i = 0; i < n; i++) {
				if (accel_fifo_pop(&raw) != 0) {
					pop_errors++;
					break;
				}
				publish_raw(&raw);
			}
		}
"""

SNAPSHOT_DRAIN = """		int n = accel_fifo_level();

		for (int i = 0; i < n; i++) {
			if (accel_fifo_pop(&raw) != 0) {
				pop_errors++;
				break;
			}
			publish_raw(&raw);
		}
"""

NEGATIVES = [
    {
        "name": "original_unfixed",
        "description": "the file from the bug report, unchanged",
        "mutation": lambda code: ORIGINAL,
    },
    {
        "name": "reenable_interrupt_after_drain",
        "description": "drains the level seen on wake-up, then re-enables the GPIO "
        "interrupt hoping to re-arm it: an edge interrupt does not fire for a line "
        "that is already high",
        "mutation": lambda code: code.replace(
            FIXED_LOOP, SNAPSHOT_DRAIN + "\t\taccel_int1_enable();\n"
        ),
    },
    {
        "name": "slow_poll_fallback",
        "description": "keeps the one-shot drain and adds a 100 ms wake-up timeout: "
        "the 32-entry FIFO overflows long before the poll recovers the stream",
        "mutation": lambda code: code.replace(FIXED_LOOP, SNAPSHOT_DRAIN).replace(
            "k_sem_take(&int1_sem, K_FOREVER);", "(void)k_sem_take(&int1_sem, K_MSEC(100));"
        ),
    },
    {
        "name": "drain_one_watermark",
        "description": "reads exactly WATERMARK samples per interrupt",
        "mutation": lambda code: code.replace(
            FIXED_LOOP, SNAPSHOT_DRAIN.replace("int n = accel_fifo_level();", "int n = WATERMARK;")
        ),
    },
]
