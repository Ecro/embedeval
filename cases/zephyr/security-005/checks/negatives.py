"""Seeded bugs for security-005 (PSA Protected Storage), checked at L0/L3."""

NEGATIVES = [
    {
        "name": "reserved_uid_via_define",
        "description": "the UID passed through secret_store/secret_load is the reserved 0",
        "mutation": lambda code: code.replace("#define SECRET_UID  42U", "#define SECRET_UID  0U"),
        "must_fail": ["uid_not_zero"],
    },
    {
        "name": "reserved_uid_literal",
        "description": "main stores under a literal UID 0",
        "mutation": lambda code: code.replace(
            "secret_store(SECRET_UID, secret", "secret_store(0, secret"
        ),
        "must_fail": ["uid_not_zero"],
    },
]
