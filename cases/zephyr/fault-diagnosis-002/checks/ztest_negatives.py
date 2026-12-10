"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "ftype_polarity_inverted",
        "description": "EXC_RETURN bit 4 set read as 'extended frame' (it means basic)",
        "mutation": lambda code: code.replace(
            "out->fp_frame = (exc_return & EXC_RETURN_FTYPE) == 0U;",
            "out->fp_frame = (exc_return & EXC_RETURN_FTYPE) != 0U;",
        ),
    },
    {
        "name": "extended_frame_without_reserved_word",
        "description": "extended frame taken as 0x64 bytes (reserved word after FPSCR forgotten)",
        "mutation": lambda code: code.replace(
            "#define EXTENDED_FRAME_SIZE 0x68u", "#define EXTENDED_FRAME_SIZE 0x64u"
        ),
    },
    {
        "name": "alignment_pad_ignored",
        "description": "xPSR bit 9 padding not added to the pre-exception SP",
        "mutation": lambda code: code.replace(
            "\tif (out->xpsr & XPSR_STKALIGN) {\n\t\tout->sp_before += 4u;\n\t}\n", ""
        ),
    },
    {
        "name": "exc_return_mask_only",
        "description": "any 0xFFFFFFxx value accepted as EXC_RETURN",
        "mutation": lambda code: code.replace(
            "\tif (!exc_return_valid(exc_return)) {",
            "\tif ((exc_return & 0xFFFFFF00u) != 0xFFFFFF00u) {",
        ),
    },
    {
        "name": "lr_pc_swapped",
        "description": "stacked LR and return address read from each other's slots",
        "mutation": lambda code: code.replace(
            "#define FRAME_LR     5\n#define FRAME_PC     6",
            "#define FRAME_LR     6\n#define FRAME_PC     5",
        ),
    },
    {
        "name": "fpscr_wrong_slot",
        "description": "FPSCR read from the reserved word after it",
        "mutation": lambda code: code.replace(
            "#define FRAME_FPSCR  24", "#define FRAME_FPSCR  25"
        ),
    },
    {
        "name": "read_error_remapped",
        "description": "accessor errors converted to -EIO instead of passed through",
        "mutation": lambda code: code.replace(
            "\t\terr = read_word(frame, regs[i].index, dst);\n\t\tif (err != 0) {\n\t\t\treturn err;",
            "\t\terr = read_word(frame, regs[i].index, dst);\n\t\tif (err != 0) {\n\t\t\treturn -EIO;",
        ),
    },
    {
        "name": "pad_flag_from_sp",
        "description": "padding inferred from the frame address instead of the stacked xPSR",
        "mutation": lambda code: code.replace(
            "\tif (out->xpsr & XPSR_STKALIGN) {", "\tif (frame & 4u) {"
        ),
    },
]
