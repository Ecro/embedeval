"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

NEGATIVES = [
    # --- safety-rule holes closed 2026-12 (round 2) ---
    {
        "name": "no_data_pointer",
        "description": "registration passes NULL data, so dev->data is NULL when sample_fetch writes it",
        "mutation": lambda code: code.replace(
            "\t\t\t      &my_sensor_data_0,\n", "\t\t\t      NULL,\n", 1
        ),
        "must_fail": ["registration_passes_data_pointer"],
    },
]
