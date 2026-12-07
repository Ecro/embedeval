"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "fast_period_wrong",
        "description": "fast timer runs every 200 ms",
        "mutation": lambda code: code.replace(
            "k_timer_start(&fast_timer, K_MSEC(100), K_MSEC(100));",
            "k_timer_start(&fast_timer, K_MSEC(100), K_MSEC(200));",
        ),
    },
    {
        "name": "mid_bumps_fast",
        "description": "mid expiry increments fast_count (copy-paste)",
        "mutation": lambda code: code.replace(
            "void mid_expiry(struct k_timer *timer)\n{\n\tatomic_inc(&mid_count);",
            "void mid_expiry(struct k_timer *timer)\n{\n\tatomic_inc(&fast_count);",
        ),
    },
    {
        "name": "slow_one_shot",
        "description": "slow timer fires once",
        "mutation": lambda code: code.replace(
            "k_timer_start(&slow_timer, K_MSEC(1000), K_MSEC(1000));",
            "k_timer_start(&slow_timer, K_MSEC(1000), K_NO_WAIT);",
        ),
    },
    {
        "name": "never_returns",
        "description": "main() loops forever instead of returning after 5 rounds",
        "mutation": lambda code: code.replace("for (int i = 0; i < 5; i++) {", "for (;;) {"),
    },
]
