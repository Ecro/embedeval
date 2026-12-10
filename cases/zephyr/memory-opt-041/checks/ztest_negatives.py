"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "keeps_lent_buffer_without_ref",
        "description": "queues the RX callback's buffer without nb_ref(): the link layer frees it on return (use after free)",
        "mutation": lambda code: code.replace(
            "\tnb_ref(nb);\n\tif (k_msgq_put(&relay_q, &item, K_NO_WAIT) != 0) {\n\t\tnb_unref(nb);\n",
            "\tif (k_msgq_put(&relay_q, &item, K_NO_WAIT) != 0) {\n",
        ),
    },
    {
        "name": "unref_after_successful_send",
        "description": "drops its reference after link_send() returned 0, although the link layer took it over",
        "mutation": lambda code: code.replace(
            "\t\t\tatomic_inc(&stat_forwarded);\n",
            "\t\t\tatomic_inc(&stat_forwarded);\n\t\t\tnb_unref(nb);\n",
        ),
    },
    {
        "name": "leak_when_port_down",
        "description": "counts a frame for a down port as dropped but keeps the reference (pool leak)",
        "mutation": lambda code: code.replace(
            "\t\t\t/* -ENETDOWN (or a bad frame): still ours to drop */\n\t\t\trelay_drop(nb);\n",
            "\t\t\tatomic_inc(&stat_dropped);\n",
        ),
    },
    {
        "name": "leak_on_hop_limit_drop",
        "description": "drops expired frames without releasing the buffer",
        "mutation": lambda code: code.replace(
            "\tif (nb->len == 0 || nb->data[0] <= 1) {\n\t\trelay_drop(nb);\n",
            "\tif (nb->len == 0 || nb->data[0] <= 1) {\n\t\tatomic_inc(&stat_dropped);\n",
        ),
    },
    {
        "name": "drops_on_full_tx_queue",
        "description": "treats -EAGAIN like any other error and drops the frame",
        "mutation": lambda code: code.replace("if (err != -EAGAIN) {", "if (err != 0) {"),
    },
    {
        "name": "sends_from_rx_callback",
        "description": "forwards straight from the RX callback, i.e. calls link_send() in interrupt context",
        "mutation": lambda code: code.replace(
            "\tnb_ref(nb);\n\tif (k_msgq_put(&relay_q, &item, K_NO_WAIT) != 0) {\n\t\tnb_unref(nb);\n\t\tatomic_inc(&stat_dropped);\n\t}\n",
            "\tnb_ref(nb);\n\t(void)item;\n\trelay_forward(nb, port == 0 ? 1 : 0);\n",
        ).replace(
            "/* Interrupt context: keep a reference",
            "static void relay_forward(struct netbuf *nb, int out_port);\n\n/* Interrupt context: keep a reference",
        ),
    },
    {
        "name": "queue_shorter_than_burst",
        "description": "relay queue of 4 entries loses frames of a 6-frame burst",
        "mutation": lambda code: code.replace(
            "#define RELAY_QUEUE_DEPTH 6", "#define RELAY_QUEUE_DEPTH 4"
        ),
    },
    {
        "name": "leak_when_relay_queue_full",
        "description": "takes a reference before queueing but keeps it when the queue is full",
        "mutation": lambda code: code.replace(
            "\tif (k_msgq_put(&relay_q, &item, K_NO_WAIT) != 0) {\n\t\tnb_unref(nb);\n",
            "\tif (k_msgq_put(&relay_q, &item, K_NO_WAIT) != 0) {\n",
        ),
    },
]
