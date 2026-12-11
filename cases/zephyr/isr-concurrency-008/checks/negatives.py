"""Negative tests for lock-free SPSC ring queue.

Reference: cases/isr-concurrency-008/reference/main.c
Checks:    cases/isr-concurrency-008/checks/static.py  (memory_barrier_present,
            bitwise_mask_not_modulo, atomic_t_for_indices)

The reference uses:
  - compiler_barrier() between data write and atomic_set (index advance)
  - QUEUE_MASK = (QUEUE_SIZE - 1)  with  buf[w & QUEUE_MASK]  (bitwise mask)
  - atomic_t write_idx / read_idx  with  atomic_get / atomic_set

Mutation strategy
-----------------
* missing_barrier     : removes all 'compiler_barrier' lines and advances the
  indices with relaxed stores (Zephyr's atomic_set() is itself a full barrier,
  so dropping only the fence is not a bug) → memory_barrier_present fails.

* modulo_instead_of_mask : replaces the QUEUE_MASK define and all '& QUEUE_MASK' usages
  with '% QUEUE_SIZE'.  Static check looks for '& (SIZE-1)' or '& *MASK*' — both absent
  → bitwise_mask_not_modulo fails.

* plain_int_indices   : replaces 'atomic_t' declarations with 'uint32_t' and rewrites
  atomic_get / atomic_set to plain reads/writes.
  Static check looks for 'atomic_t' keyword → atomic_t_for_indices fails.
"""


def _remove_lines(code: str, pattern: str) -> str:
    """Remove all lines containing *pattern*."""
    return "\n".join(line for line in code.splitlines() if pattern not in line)


def _relaxed_publish(code: str) -> str:
    """Advance both indices with relaxed GCC atomic stores (no ordering),
    instead of Zephyr's atomic_set(), which is a full barrier."""
    return code.replace(
        "atomic_set(&q->write_idx, w + 1);",
        "__atomic_store_n(&q->write_idx, w + 1, __ATOMIC_RELAXED);",
    ).replace(
        "atomic_set(&q->read_idx, r + 1);",
        "__atomic_store_n(&q->read_idx, r + 1, __ATOMIC_RELAXED);",
    )


NEGATIVES = [
    {
        "name": "missing_barrier",
        "description": "No memory barrier before index advance — consumer may read stale data",
        # Zephyr's atomic_set() is itself a full barrier, so the bug needs an
        # index advance that orders nothing: a relaxed store, and no fence.
        "mutation": lambda code: _relaxed_publish(
            _remove_lines(code, "compiler_barrier")
        ),
        "must_fail": [
            "memory_barrier_present",
            "barrier_between_data_and_index_update",
        ],
    },
    {
        "name": "modulo_instead_of_mask",
        "description": "Modulo % used instead of bitwise & mask — slower and semantically fragile",
        # Replace the QUEUE_MASK define so it no longer looks like a mask constant,
        # then replace all '& QUEUE_MASK' usages with '% QUEUE_SIZE'.
        "mutation": lambda code: code.replace(
            "#define QUEUE_MASK (QUEUE_SIZE - 1)", "#define QUEUE_MOD QUEUE_SIZE"
        ).replace("& QUEUE_MASK", "% QUEUE_SIZE"),
        "must_fail": ["bitwise_mask_not_modulo"],
    },
    {
        "name": "plain_int_indices",
        "description": "Plain uint32_t indices instead of atomic_t — data race between ISR and thread",
        "mutation": lambda code: (
            code
            # Replace atomic_t field declarations with plain uint32_t
            .replace("\tatomic_t   write_idx;", "\tuint32_t   write_idx;")
            .replace("\tatomic_t   read_idx;", "\tuint32_t   read_idx;")
            # Replace atomic_get() reads with plain dereference
            .replace(
                "atomic_val_t w = atomic_get(&q->write_idx);",
                "uint32_t w = q->write_idx;",
            )
            .replace(
                "atomic_val_t r = atomic_get(&q->read_idx);",
                "uint32_t r = q->read_idx;",
            )
            # Replace atomic_set() writes with plain assignment
            .replace("atomic_set(&q->write_idx, w + 1);", "q->write_idx = w + 1;")
            .replace("atomic_set(&q->read_idx, r + 1);", "q->read_idx = r + 1;")
            # Replace the initialization atomic_set calls in main
            .replace("atomic_set(&q.write_idx, 0);", "q.write_idx = 0;")
            .replace("atomic_set(&q.read_idx, 0);", "q.read_idx = 0;")
        ),
        "must_fail": ["atomic_t_for_indices"],
    },
    # --- Subtle ---
    {
        "name": "volatile_instead_of_atomic",
        "mutation": lambda code: (
            code.replace("atomic_t", "volatile uint32_t")
            .replace("atomic_get(&", "(")
            .replace("atomic_set(&", "*(")
            .replace(", w + 1)", " = w + 1)")
            .replace(", r + 1)", " = r + 1)")
            .replace(", 0)", " = 0)")
        ),
        "should_fail": ["atomic_t_for_indices"],
        "bug_description": "volatile is NOT atomic — read-modify-write race on multi-core or with optimizing compiler",
    },
    {
        "name": "advance_read_before_read",
        "description": "spsc_pop releases read_idx before copying the byte out",
        "mutation": lambda code: code.replace(
            "\t*val = q->buf[r & QUEUE_MASK];\n\n"
            "\t/* Ensure read is complete before advancing the index */\n"
            "\tcompiler_barrier();\n\tatomic_set(&q->read_idx, r + 1);",
            "\tatomic_set(&q->read_idx, r + 1);\n\t*val = q->buf[r & QUEUE_MASK];",
            1,
        ),
        "must_fail": ["slot_access_before_index_advance"],
    },
    {
        "name": "advance_write_before_store",
        "description": "spsc_push publishes write_idx before storing the byte",
        "mutation": lambda code: code.replace(
            "\tq->buf[w & QUEUE_MASK] = val;\n",
            "",
            1,
        ).replace(
            "\tatomic_set(&q->write_idx, w + 1);\n",
            "\tatomic_set(&q->write_idx, w + 1);\n\tq->buf[w & QUEUE_MASK] = val;\n",
            1,
        ),
        "must_fail": ["slot_access_before_index_advance"],
    },
    {
        "name": "barrier_after_publish",
        "description": "spsc_push's barrier follows the write_idx advance: "
        "it orders nothing",
        "mutation": lambda code: _relaxed_publish(
            code.replace(
                "\tcompiler_barrier();\n\tatomic_set(&q->write_idx, w + 1);",
                "\tatomic_set(&q->write_idx, w + 1);\n\tcompiler_barrier();",
                1,
            )
        ),
        "must_fail": ["barrier_between_data_and_index_update"],
    },
    {
        "name": "barrier_before_data_write",
        "description": "spsc_push's only barrier sits before the data write "
        "(the check accepts any barrier inside the write..advance window, "
        "not the first one)",
        "mutation": lambda code: _relaxed_publish(
            code.replace(
                "\tq->buf[w & QUEUE_MASK] = val;\n\n"
                "\t/* Ensure write is visible before advancing the index */\n"
                "\tcompiler_barrier();\n",
                "\tcompiler_barrier();\n\tq->buf[w & QUEUE_MASK] = val;\n\n",
                1,
            )
        ),
        "must_fail": ["barrier_between_data_and_index_update"],
    },
    {
        "name": "modulo_with_pow2_build_assert",
        "description": "indexing uses % QUEUE_SIZE; the only '& (N - 1U)' is a "
        "BUILD_ASSERT that the size is a power of 2",
        "mutation": lambda code: code.replace(
            "#define QUEUE_MASK (QUEUE_SIZE - 1)",
            "BUILD_ASSERT((QUEUE_SIZE & (QUEUE_SIZE - 1U)) == 0U, \"pow2\");",
        ).replace("& QUEUE_MASK", "% QUEUE_SIZE"),
        "must_fail": ["bitwise_mask_not_modulo"],
    },
    {
        "name": "relaxed_explicit_publish_no_barrier",
        "description": "fences removed and the indices advanced with "
        "atomic_store_explicit(..., memory_order_relaxed): no ordering at all",
        "mutation": lambda code: _remove_lines(code, "compiler_barrier")
        .replace(
            "atomic_set(&q->write_idx, w + 1);",
            "atomic_store_explicit(&q->write_idx, w + 1, memory_order_relaxed);",
        )
        .replace(
            "atomic_set(&q->read_idx, r + 1);",
            "atomic_store_explicit(&q->read_idx, r + 1, memory_order_relaxed);",
        ),
        "must_fail": [
            "memory_barrier_present",
            "barrier_between_data_and_index_update",
        ],
    },
]
