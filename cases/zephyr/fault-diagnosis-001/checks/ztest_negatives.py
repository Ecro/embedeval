"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "ufsr_packed_layout",
        "description": "UNALIGNED/DIVBYZERO taken as UFSR bits 4/5 (CFSR 20/21) instead of 8/9 (CFSR 24/25)",
        "mutation": lambda code: code.replace(
            "#define CFSR_UNALIGNED   BIT(24)\n#define CFSR_DIVBYZERO   BIT(25)",
            "#define CFSR_UNALIGNED   BIT(20)\n#define CFSR_DIVBYZERO   BIT(21)",
        ),
    },
    {
        "name": "forced_before_cfsr",
        "description": "HFSR.FORCED reported as the cause even when CFSR records the escalated fault",
        "mutation": lambda code: code.replace(
            "\t\tout->cause = FAULT_HARD_VECTOR_READ;\n\t\treturn;\n\t}\n",
            "\t\tout->cause = FAULT_HARD_VECTOR_READ;\n\t\treturn;\n\t}\n"
            "\tif (regs->hfsr & HFSR_FORCED) {\n\t\tout->cause = FAULT_HARD_FORCED;\n\t\treturn;\n\t}\n",
        ),
    },
    {
        "name": "address_from_any_valid_bit",
        "description": "fault address reported whenever MMARVALID/BFARVALID is set, regardless of the cause's class",
        "mutation": lambda code: code.replace(
            "if (c->cls == CLASS_MEMMANAGE && (regs->cfsr & CFSR_MMARVALID))",
            "if (regs->cfsr & CFSR_MMARVALID)",
        ).replace(
            "if (c->cls == CLASS_BUSFAULT && (regs->cfsr & CFSR_BFARVALID))",
            "if (regs->cfsr & CFSR_BFARVALID)",
        ),
    },
    {
        "name": "no_lazy_fp_bits",
        "description": "MLSPERR/LSPERR (FP lazy state preservation) not decoded",
        "mutation": lambda code: code.replace(
            "\t{ CFSR_MLSPERR, FAULT_MM_LAZY_FP, CLASS_MEMMANAGE },\n", ""
        ).replace("\t{ CFSR_LSPERR, FAULT_BUS_LAZY_FP, CLASS_BUSFAULT },\n", ""),
    },
    {
        "name": "vecttbl_after_cfsr",
        "description": "HFSR.VECTTBL only checked after the CFSR causes",
        "mutation": lambda code: code.replace(
            "\tif (regs->hfsr & HFSR_FORCED) {\n\t\tout->cause = FAULT_HARD_FORCED;\n\t}\n",
            "\tif (regs->hfsr & HFSR_VECTTBL) {\n\t\tout->cause = FAULT_HARD_VECTOR_READ;\n"
            "\t} else if (regs->hfsr & HFSR_FORCED) {\n\t\tout->cause = FAULT_HARD_FORCED;\n\t}\n",
        ).replace(
            "\tif (regs->hfsr & HFSR_VECTTBL) {\n\t\tout->cause = FAULT_HARD_VECTOR_READ;\n\t\treturn;\n\t}\n",
            "",
        ),
    },
    {
        "name": "highest_bit_wins",
        "description": "the UsageFault end of CFSR is scanned first (highest bit number wins)",
        "mutation": lambda code: code.replace(
            "\tfor (size_t i = 0; i < ARRAY_SIZE(cause_table); i++) {\n"
            "\t\tconst struct cause_bit *c = &cause_table[i];",
            "\tfor (size_t j = ARRAY_SIZE(cause_table); j-- > 0;) {\n"
            "\t\tconst struct cause_bit *c = &cause_table[j];",
        ),
    },
    {
        "name": "stale_addr_when_invalid",
        "description": "addr left untouched (not zeroed) when no valid address applies",
        "mutation": lambda code: code.replace(
            "\tout->addr_valid = false;\n\tout->addr = 0;\n", "\tout->addr_valid = false;\n"
        ),
    },
]
