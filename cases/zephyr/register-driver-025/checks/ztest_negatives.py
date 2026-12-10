"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

from pathlib import Path

ORIGINAL = (Path(__file__).resolve().parent.parent / "context" / "main.c").read_text()

READ_THEN_ACK = """		uint32_t frame = hw_read32(LNK_RXDATA);

		hw_write32(LNK_STATUS, ST_RXF);
"""

NEGATIVES = [
    {
        "name": "original_unfixed",
        "description": "the file from the bug report, unchanged",
        "mutation": lambda code: ORIGINAL,
    },
    {
        "name": "only_rx_order_fixed",
        "description": "reads RXDATA before acknowledging but still acknowledges RXF "
        "with a read-modify-write of STATUS",
        "mutation": lambda code: code.replace(
            READ_THEN_ACK,
            "\t\tuint32_t frame = hw_read32(LNK_RXDATA);\n\n\t\treg_set_bits(LNK_STATUS, ST_RXF);\n",
        ),
    },
    {
        "name": "only_w1c_fixed",
        "description": "writes only the RXF bit, but before reading RXDATA",
        "mutation": lambda code: code.replace(
            READ_THEN_ACK,
            "\t\thw_write32(LNK_STATUS, ST_RXF);\n\t\tuint32_t frame = hw_read32(LNK_RXDATA);\n",
        ),
    },
    {
        "name": "txc_ack_read_modify_write",
        "description": "fixes the RX path but acknowledges TXC with a read-modify-write",
        "mutation": lambda code: code.replace(
            "hw_write32(LNK_STATUS, ST_TXC); /* W1C: this bit only */",
            "reg_set_bits(LNK_STATUS, ST_TXC);",
        ),
    },
    {
        "name": "ack_all_seen_first",
        "description": "clears every flag of the snapshot at the top of the ISR, "
        "before RXDATA is read",
        "mutation": lambda code: code.replace(
            "\tuint32_t st = hw_read32(LNK_STATUS);\n",
            "\tuint32_t st = hw_read32(LNK_STATUS);\n\n\thw_write32(LNK_STATUS, st);\n",
        ),
    },
]
