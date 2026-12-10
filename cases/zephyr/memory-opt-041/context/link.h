/*
 * link.h - frame link layer for the two Ethernet-like ports (0 and 1).
 *
 * RECEIVE
 *   The PHY driver's interrupt handler copies each received frame into a
 *   netbuf and calls the port's RX callback with it, still in interrupt
 *   context. The buffer is LENT to the callback: the link layer drops its
 *   own reference as soon as the callback returns. A callback that wants to
 *   keep the frame must take its own reference with nb_ref() before it
 *   returns, and then owns (and must eventually drop) that reference.
 *   RX callbacks must not block.
 *   If the pool is empty when a frame arrives, the link layer drops the
 *   frame and counts it (link_rx_dropped()); the callback is not called.
 *
 * TRANSMIT
 *   link_send() queues a buffer on a port's TX queue (LINK_TXQ_DEPTH
 *   entries); the port's TX thread transmits it later and then drops the
 *   reference.
 *     - Returns 0: the link layer has taken over the caller's reference.
 *       The caller must not touch the buffer or drop that reference again.
 *     - Returns < 0: nothing was queued; the caller still owns its
 *       reference.
 *         -EAGAIN    TX queue full; the port is transmitting, try later.
 *         -ENETDOWN  port is down (no carrier); frames cannot be sent.
 *         -EINVAL    bad port or buffer.
 *         -EPERM     called from interrupt context (not allowed: thread
 *                    context only).
 *
 * Breaking these rules is counted by link_misuse_count().
 */
#ifndef LINK_H
#define LINK_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "netbuf.h"

#define LINK_PORTS      2
#define LINK_TXQ_DEPTH  4

typedef void (*link_rx_cb_t)(int port, struct netbuf *nb, void *user);

/* Install the RX callback of a port (one per port; NULL removes it). */
int link_set_rx_cb(int port, link_rx_cb_t cb, void *user);

/* Queue a frame for transmission. See TRANSMIT above. Thread context only. */
int link_send(int port, struct netbuf *nb);

bool link_is_up(int port);
unsigned int link_rx_dropped(int port);
unsigned int link_misuse_count(void);

/*
 * PHY driver interface (called by the board's PHY driver, not by
 * applications). phy_tx() is implemented by the PHY driver: it transmits
 * one frame and blocks until the wire has taken it.
 */
void link_phy_rx_isr(int port, const uint8_t *frame, size_t len);
void link_phy_carrier(int port, bool up);
int phy_tx(int port, const uint8_t *data, size_t len);

#endif /* LINK_H */
