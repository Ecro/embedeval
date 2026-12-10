"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and make the hidden tests fail;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "motorola_start_bit_as_lsb",
        "description": (
            "Motorola start bit read as the LSB (the 'Motorola LSB' convention of "
            "some tools) instead of the MSB that a DBC file stores"
        ),
        "mutation": lambda code: code.replace(
            "\t/* walk from the MSB (start bit) towards the LSB */\n"
            "\tunsigned int pos = s->start;\n\n"
            "\tfor (unsigned int i = s->length - 1U; i > k; i--) {\n"
            "\t\tif ((pos % 8U) == 0U) {\n"
            "\t\t\tpos += 15U; /* bit 0 of byte n -> bit 7 of byte n + 1 */\n"
            "\t\t} else {\n"
            "\t\t\tpos--;\n"
            "\t\t}\n"
            "\t}\n",
            "\tunsigned int pos = s->start;\n\n"
            "\tfor (unsigned int i = 0; i < k; i++) {\n"
            "\t\tif ((pos % 8U) == 7U) {\n"
            "\t\t\tpos -= 15U;\n"
            "\t\t} else {\n"
            "\t\t\tpos++;\n"
            "\t\t}\n"
            "\t}\n"
            "\tpos %= 64U; /* keep the seeded bug inside the payload */\n",
        ),
    },
    {
        "name": "motorola_linear_crossing",
        "description": (
            "Motorola signal continues at bit 7 of the previous byte (linear "
            "MSB-first numbering) instead of the next byte"
        ),
        "mutation": lambda code: code.replace(
            "\t\t\tpos += 15U; /* bit 0 of byte n -> bit 7 of byte n + 1 */\n",
            "\t\t\tpos = (pos + 63U) % 64U; /* bit 7 of the previous byte */\n",
        ),
    },
    {
        "name": "round_half_up_by_adding_half",
        "description": "(int)(x + 0.5): negative halfway values round towards zero",
        "mutation": lambda code: code.replace(
            "(int64_t)round((phys - s->offset) / s->factor)",
            "(int64_t)((phys - s->offset) / s->factor + 0.5)",
        ),
    },
    {
        "name": "truncate_instead_of_round",
        "description": "raw value truncated towards zero",
        "mutation": lambda code: code.replace(
            "(int64_t)round((phys - s->offset) / s->factor)",
            "(int64_t)trunc((phys - s->offset) / s->factor)",
        ),
    },
    {
        "name": "no_sign_extension",
        "description": "signed raw values decoded without sign extension",
        "mutation": lambda code: code.replace(
            "if (s->is_signed && ((raw >> (s->length - 1U)) & 1U)) {",
            "if (false) {",
        ),
    },
    {
        "name": "no_physical_clamp",
        "description": (
            "no clamping to [min|max]: out-of-range values are just masked to the "
            "signal width, and the clamp count stays 0"
        ),
        "mutation": lambda code: code.replace(
            "\t\tif (phys > s->max) {\n\t\t\tphys = s->max;\n\t\t\tclamped++;\n"
            "\t\t} else if (phys < s->min) {\n\t\t\tphys = s->min;\n\t\t\tclamped++;\n\t\t}\n",
            "",
        ),
    },
    {
        "name": "pack_ors_into_caller_buffer",
        "description": "pack only sets bits, so the caller's previous buffer contents leak",
        "mutation": lambda code: code.replace("\tmemset(data, 0, 8);\n", "").replace(
            "\t\t} else {\n\t\t\tdata[pos / 8U] &= (uint8_t)~mask;\n\t\t}\n", "\t\t}\n"
        ),
    },
    {
        "name": "sent_as_extended_id",
        "description": "the message is sent with a 29-bit identifier",
        "mutation": lambda code: code.replace(
            "\t\t.id = VEHICLE_STATUS_ID,\n\t\t.flags = 0U,\n",
            "\t\t.id = VEHICLE_STATUS_ID,\n\t\t.flags = CAN_FRAME_IDE,\n",
        ),
    },
]
