"""Negative tests for security-007: TLS mutual-auth credential registration.

Reference: cases/zephyr/security-007/reference/main.c
Checks:    cases/zephyr/security-007/checks/behavior.py

The reference returns from main on any failed tls_credential_add, so
"TLS CREDS OK" is only printed when all three credentials registered.

Mutation strategy
-----------------
* continue_after_failure : the error blocks print "TLS CREDS FAILED" but fall
  through, so a failure is followed by "TLS CREDS OK".
* failure_recorded_but_not_gating : the error blocks set a flag, but the OK
  print is unconditional — recording a failure nobody reads is the same bug.
"""

NEGATIVES = [
    {
        "name": "continue_after_failure",
        "description": "Credential failure printed, then execution continues to TLS CREDS OK",
        "mutation": lambda code: code.replace("\t\treturn ret;\n", ""),
        "must_fail": ["error_path_returns_early"],
    },
    {
        "name": "failure_recorded_but_not_gating",
        "description": "Failure flag set in the error block but the OK print ignores it",
        "mutation": lambda code: code.replace("\t\treturn ret;\n", "\t\tfailed = 1;\n"),
        "must_fail": ["error_path_returns_early"],
    },
]
