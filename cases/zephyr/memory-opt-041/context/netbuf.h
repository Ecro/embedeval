/*
 * netbuf.h - fixed pool of reference-counted frame buffers.
 *
 * Every frame in the system lives in a struct netbuf taken from one static
 * pool of NB_COUNT buffers. There is no other frame storage: when the pool is
 * empty, the link layer drops incoming frames.
 *
 * OWNERSHIP RULES
 *   - nb_alloc() returns a buffer holding one reference. The caller owns it.
 *   - nb_ref() adds a reference. Whoever calls nb_ref() owns the new
 *     reference.
 *   - Every reference is dropped exactly once, with nb_unref(), by its owner.
 *     The buffer goes back to the pool when the last reference is dropped;
 *     its contents are poisoned at that point.
 *   - A function that "takes over" a reference (see link_send()) becomes its
 *     owner; the caller must not use or drop that reference afterwards.
 *   - Only touch data/len of a buffer while you own a reference to it.
 *
 * CONTEXT
 *   - nb_ref(), nb_unref() and nb_alloc(K_NO_WAIT) may be called from any
 *     context, including interrupts.
 *   - nb_alloc() with any other timeout is thread context only.
 *
 * Breaking these rules is counted by nb_misuse_count() (debug builds keep
 * the check enabled in the field; a non-zero count is a bug report).
 */
#ifndef NETBUF_H
#define NETBUF_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <zephyr/kernel.h>

#define NB_COUNT     8
#define NB_DATA_SIZE 128

struct netbuf {
	uint16_t len;                /* bytes used in data[] */
	uint8_t data[NB_DATA_SIZE];
	/* private to netbuf.c */
	uint8_t refs;
};

/* Take a buffer from the pool (len = 0, one reference). NULL on timeout. */
struct netbuf *nb_alloc(k_timeout_t timeout);

/* Add a reference to a live buffer. */
void nb_ref(struct netbuf *nb);

/* Drop one reference; the last one returns the buffer to the pool. */
void nb_unref(struct netbuf *nb);

/* Buffers currently free in the pool. */
unsigned int nb_free_count(void);

/* Diagnostics: number of rule violations seen, and the latest one. */
unsigned int nb_misuse_count(void);
const char *nb_misuse_last(void);

/* For the link layer's sanity checks: pool buffer with a reference held? */
bool nb_is_live(const struct netbuf *nb);

#endif /* NETBUF_H */
