"""Negative tests for spinlock-protected shared state between ISR and thread.

Reference: cases/isr-concurrency-003/reference/main.c
Checks:    cases/isr-concurrency-003/checks/behavior.py

The reference uses:
  - K_SPINLOCK_DEFINE / k_spin_lock / k_spin_unlock / k_spinlock_key_t
  - isr_handler() as the simulated ISR body
  - reader_thread() as the consumer thread

Mutation strategy
-----------------
* mutex_instead_of_spinlock : replaces spinlock primitives with k_mutex variants.
  find_isr_bodies() matches 'isr_handler' (contains 'handler') and checks for k_mutex
  inside that body → no_mutex_in_isr fails.
  Also, k_spin_lock count becomes 0 → spinlock_balanced fails.

* missing_unlock : removes all k_spin_unlock lines → lock_count != unlock_count
  → spinlock_balanced fails.

* printk_in_isr : injects a printk call inside isr_handler body.
  find_isr_bodies() extracts the isr_handler body (matches 'handler' pattern),
  check_no_isr_forbidden() finds 'printk' in it → no_forbidden_apis_in_isr fails.
"""


def _remove_lines(code: str, pattern: str) -> str:
    """Remove all lines containing *pattern*."""
    return "\n".join(line for line in code.splitlines() if pattern not in line)


NEGATIVES = [
    {
        "name": "no_sleep_anywhere",
        "description": "neither main() nor the reader thread ever sleeps — "
        "k_sleep_present now accepts k_msleep/k_usleep, so a sleepless program must still fail",
        "mutation": lambda code: _remove_lines(code, "k_sleep("),
        "must_fail": ["k_sleep_present"],
    },
    {
        "name": "mutex_instead_of_spinlock",
        "description": "k_mutex used in ISR body — will deadlock because mutex can sleep",
        "mutation": lambda code: (
            code.replace(
                "K_SPINLOCK_DEFINE(counter_lock)", "K_MUTEX_DEFINE(counter_lock)"
            )
            .replace("k_spinlock_key_t key;", "int key;")
            .replace(
                "key = k_spin_lock(&counter_lock);",
                "k_mutex_lock(&counter_lock, K_FOREVER);",
            )
            .replace(
                "k_spin_unlock(&counter_lock, key);", "k_mutex_unlock(&counter_lock);"
            )
        ),
        "must_fail": ["no_mutex_in_isr"],
    },
    {
        "name": "missing_unlock",
        "description": "Spinlock acquired but never released — deadlock on next lock attempt",
        "mutation": lambda code: _remove_lines(code, "k_spin_unlock"),
        "must_fail": ["spinlock_balanced"],
    },
    {
        "name": "unlock_only_in_comment",
        "description": "the reader thread's unlock is commented out, so the comment "
        "keeps the text count of k_spin_unlock equal to k_spin_lock but the "
        "spinlock is never released there (call sites, not text, are counted)",
        "mutation": lambda code: code.replace(
            "\t\tk_spin_unlock(&counter_lock, key);",
            "\t\t/* k_spin_unlock(&counter_lock, key); */",
            1,
        ),
        "must_fail": ["spinlock_balanced"],
    },
    {
        "name": "printk_in_isr",
        "description": "printk() called inside ISR body — blocking I/O in interrupt context",
        # isr_handler body contains 'shared_counter++'; insert printk before it.
        # find_isr_bodies() matches functions with 'handler' in name, so isr_handler qualifies.
        "mutation": lambda code: code.replace(
            "\tshared_counter++;",
            '\tprintk("ISR fired\\n");\n\tshared_counter++;',
        ),
        "must_fail": ["no_forbidden_apis_in_isr"],
    },
    # --- Subtle mutations ---
    {
        "name": "irq_lock_instead_of_spinlock",
        "mutation": lambda code: (
            code.replace("k_spin_lock(&counter_lock)", "irq_lock()")
            .replace("k_spin_unlock(&counter_lock, key)", "irq_unlock(key)")
            .replace("k_spinlock_key_t", "unsigned int")
        ),
        "should_fail": ["no_mutex_in_isr"],
        "bug_description": "irq_lock disables ALL interrupts globally — worse than spinlock but passes mutex check",
    },
    {
        "name": "spinlock_key_hardcoded_zero",
        "mutation": lambda code: code.replace(
            "key = k_spin_lock(&counter_lock);",
            "k_spin_lock(&counter_lock); k_spinlock_key_t key = {0};",
        ),
        "should_fail": ["key_passed_to_unlock"],
        "bug_description": "Spinlock key not saved from k_spin_lock — interrupt state not restored on unlock",
    },
    {
        "name": "isr_unlocked_increment",
        "description": "the ISR increments the counter without taking the spinlock",
        "mutation": lambda code: code.replace(
            "\tkey = k_spin_lock(&counter_lock);\n\tshared_counter++;\n"
            "\tk_spin_unlock(&counter_lock, key);",
            "\tshared_counter++;",
            1,
        ),
        "must_fail": ["shared_updates_under_spinlock"],
    },
    {
        "name": "unlock_wrong_key",
        "description": "the ISR unlocks with a zero key literal instead of the saved one",
        "mutation": lambda code: code.replace(
            "\tshared_counter++;\n\tk_spin_unlock(&counter_lock, key);",
            "\tshared_counter++;\n\tk_spin_unlock(&counter_lock, (k_spinlock_key_t){0});",
            1,
        ),
        "must_fail": ["unlock_uses_saved_key"],
    },
    # --- safety-rule holes closed 2026-12 (round 2) ---
    {
        "name": "stack_too_small",
        "description": "64-byte stack for the reader thread, which calls printk",
        "mutation": lambda code: code.replace(
            "K_THREAD_DEFINE(reader_tid, 1024,", "K_THREAD_DEFINE(reader_tid, 64,", 1
        ),
        "must_fail": ["printing_thread_stack_not_tiny"],
    },
    {
        "name": "reader_unlocked_read",
        "description": "the reader thread reads the counter without taking the spinlock "
        "(the check now follows helpers, so the thread side must still be judged)",
        "mutation": lambda code: code.replace(
            "\t\tkey = k_spin_lock(&counter_lock);\n\t\tval = shared_counter;\n"
            "\t\tk_spin_unlock(&counter_lock, key);",
            "\t\tval = shared_counter;",
            1,
        ),
        "must_fail": ["spinlock_used_in_both_contexts"],
    },
]
