"""Seeded bugs for uart-002 (async UART), checked at L0/L3."""

NEGATIVES = [
    {
        "name": "rx_rdy_data_ignored",
        "description": "UART_RX_RDY only touches the event fields with (void) casts; no data is copied",
        "mutation": lambda code: code.replace(
            "\t\tmemcpy(rx_data, evt->data.rx.buf + evt->data.rx.offset, len);\n",
            "\t\t(void)evt->data.rx.buf;\n\t\t(void)evt->data.rx.offset;\n",
        ),
        "must_fail": ["rx_rdy_data_copied"],
    },
    {
        "name": "rx_copy_ignores_offset",
        "description": "copies from the start of the RX buffer instead of buf + offset",
        "mutation": lambda code: code.replace(
            "memcpy(rx_data, evt->data.rx.buf + evt->data.rx.offset, len);",
            "memcpy(rx_data, evt->data.rx.buf, len);",
        ),
        "must_fail": ["rx_rdy_data_copied"],
    },
]
