/* Hidden behaviour tests for memory-opt-041 (not shown to the model).
 *
 * The suite plays the board's PHY driver: it delivers frames from real
 * interrupt context (irq_offload -> link_phy_rx_isr) and implements phy_tx(),
 * which can be stalled to fill the link layer's TX queue. The project's own
 * netbuf/link modules count every breach of their documented rules
 * (nb_misuse_count, link_misuse_count) and the pool's free count exposes
 * leaks.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <zephyr/irq_offload.h>
#include <string.h>

#include "../src/link.h"
#include "../src/netbuf.h"

int relay_init(void);
void relay_get_stats(uint32_t *forwarded, uint32_t *dropped);

/* ---- simulated PHY transmit side ---- */
struct txrec {
	int port;
	uint16_t len;
	uint8_t data[NB_DATA_SIZE];
};

#define TXLOG_MAX 64
static struct txrec txlog[TXLOG_MAX];
static volatile int ntx;
static volatile bool stalled[LINK_PORTS];

int phy_tx(int port, const uint8_t *data, size_t len)
{
	while (stalled[port]) {
		k_msleep(1);
	}
	if (ntx < TXLOG_MAX) {
		txlog[ntx].port = port;
		txlog[ntx].len = (uint16_t)len;
		memcpy(txlog[ntx].data, data, MIN(len, sizeof(txlog[ntx].data)));
	}
	ntx++;
	return 0;
}

/* ---- simulated PHY receive side (interrupt context) ---- */
struct frame {
	uint8_t hop;
	uint8_t seq;
	uint16_t len;
};

static struct {
	int port;
	const struct frame *f;
	int n;
} burst;

static void make_frame(uint8_t *buf, int port, const struct frame *f)
{
	buf[0] = f->hop;
	for (int i = 1; i < f->len; i++) {
		buf[i] = (uint8_t)(f->seq * 31u + i * 7u + port);
	}
	if (f->len > 1) {
		buf[1] = f->seq;
	}
}

static void burst_isr(const void *arg)
{
	uint8_t buf[NB_DATA_SIZE];

	ARG_UNUSED(arg);
	for (int i = 0; i < burst.n; i++) {
		make_frame(buf, burst.port, &burst.f[i]);
		link_phy_rx_isr(burst.port, buf, burst.f[i].len);
	}
}

/* Deliver n frames back to back from one interrupt. */
static void rx_burst(int port, const struct frame *f, int n)
{
	burst.port = port;
	burst.f = f;
	burst.n = n;
	irq_offload(burst_isr, NULL);
}

/* Let the relay and link threads run until every buffer is back. */
static void quiesce(void)
{
	for (int i = 0; i < 500 && nb_free_count() != NB_COUNT; i++) {
		k_msleep(1);
	}
	k_msleep(5);
}

static void expect_tx(int idx, int out_port, int in_port, const struct frame *f)
{
	uint8_t want[NB_DATA_SIZE];

	zassert_true(idx < ntx, "frame seq %u was not transmitted", f->seq);
	make_frame(want, in_port, f);
	want[0] = (uint8_t)(f->hop - 1);
	zassert_equal(txlog[idx].port, out_port, "frame %d went out of port %d, want %d", idx,
		      txlog[idx].port, out_port);
	zassert_equal(txlog[idx].len, f->len, "frame seq %u: length %u, want %u", f->seq,
		      txlog[idx].len, f->len);
	zassert_mem_equal(txlog[idx].data, want, f->len,
			  "frame seq %u: bytes differ (hop limit 0x%02x, want 0x%02x)", f->seq,
			  txlog[idx].data[0], want[0]);
}

#define assert_rules_kept()                                                                \
	do {                                                                               \
		zassert_equal(nb_misuse_count(), 0, "netbuf rule broken: %s",              \
			      nb_misuse_last());                                           \
		zassert_equal(link_misuse_count(), 0, "link rule broken (see log)");       \
	} while (0)

static uint32_t fwd0, drop0;

static void *setup(void)
{
	zassert_equal(relay_init(), 0, "relay_init failed");
	return NULL;
}

static void before(void *f)
{
	ARG_UNUSED(f);
	quiesce();
	ntx = 0;
	memset(txlog, 0, sizeof(txlog));
	relay_get_stats(&fwd0, &drop0);
}

static void after(void *f)
{
	ARG_UNUSED(f);
	stalled[0] = stalled[1] = false;
	link_phy_carrier(0, true);
	link_phy_carrier(1, true);
	quiesce();
}

static void stats_delta(uint32_t *fwd, uint32_t *drop)
{
	relay_get_stats(fwd, drop);
	*fwd -= fwd0;
	*drop -= drop0;
}

/* Prompt: every frame received on one port goes out of the other, hop limit
 * decremented, other bytes and length unchanged, in arrival order. Netbuf
 * rules: all references dropped exactly once (pool full again, no misuse);
 * link_send thread context only.
 */
ZTEST(relay, test_forward_both_directions)
{
	static const struct frame a[] = {{5, 1, 60}, {2, 2, 1}, {255, 3, NB_DATA_SIZE}};
	static const struct frame b[] = {{64, 4, 20}, {9, 5, 2}};
	uint32_t fwd, drop;

	rx_burst(0, &a[0], 1);
	quiesce();
	rx_burst(0, &a[1], 2);
	quiesce();
	rx_burst(1, b, 2);
	quiesce();

	assert_rules_kept();
	zassert_equal(ntx, 5, "%d frames transmitted, want 5", ntx);
	expect_tx(0, 1, 0, &a[0]);
	expect_tx(1, 1, 0, &a[1]);
	expect_tx(2, 1, 0, &a[2]);
	expect_tx(3, 0, 1, &b[0]);
	expect_tx(4, 0, 1, &b[1]);
	zassert_equal(nb_free_count(), NB_COUNT, "%u buffers leaked",
		      NB_COUNT - nb_free_count());
	stats_delta(&fwd, &drop);
	zassert_equal(fwd, 5, "forwarded counted %u, want 5", fwd);
	zassert_equal(drop, 0, "dropped counted %u, want 0", drop);
}

/* Prompt: hop limit 0 or 1, or length 0, is not forwarded and counts as
 * dropped. Netbuf rules: a dropped frame's reference is still dropped once.
 */
ZTEST(relay, test_hop_limit_and_empty_frames_dropped)
{
	static const struct frame f[] = {{0, 1, 10}, {1, 2, 10}, {7, 3, 0}, {2, 4, 10}};
	uint32_t fwd, drop;

	for (int i = 0; i < 3; i++) {
		rx_burst(0, f, ARRAY_SIZE(f));
		quiesce();
	}

	assert_rules_kept();
	zassert_equal(ntx, 3, "%d frames transmitted, want 3 (only hop limit 2)", ntx);
	for (int i = 0; i < 3; i++) {
		expect_tx(i, 1, 0, &f[3]);
	}
	zassert_equal(nb_free_count(), NB_COUNT, "%u buffers leaked by dropped frames",
		      NB_COUNT - nb_free_count());
	stats_delta(&fwd, &drop);
	zassert_equal(fwd, 3, "forwarded counted %u, want 3", fwd);
	zassert_equal(drop, 9, "dropped counted %u, want 9", drop);
}

/* Prompt: a burst of up to 6 frames delivered back to back before any thread
 * runs must not be lost; order kept. Link: RX callback runs in the PHY
 * interrupt and only borrows the buffer.
 */
ZTEST(relay, test_burst_of_six_from_isr)
{
	static const struct frame f[] = {{3, 1, 40}, {3, 2, 41}, {3, 3, 42},
					 {3, 4, 43}, {3, 5, 44}, {3, 6, 45}};

	rx_burst(1, f, ARRAY_SIZE(f));
	quiesce();

	assert_rules_kept();
	zassert_equal(ntx, 6, "%d of 6 burst frames transmitted", ntx);
	for (int i = 0; i < 6; i++) {
		expect_tx(i, 0, 1, &f[i]);
	}
	zassert_equal(nb_free_count(), NB_COUNT, "%u buffers leaked",
		      NB_COUNT - nb_free_count());
}

/* Prompt: when the destination TX queue is full the relay retries until the
 * frame is accepted, never dropping it; order kept. Link: on -EAGAIN the
 * caller still owns its reference (must neither drop it nor lose it).
 */
ZTEST(relay, test_tx_queue_full_waits_and_keeps_order)
{
	static const struct frame f[] = {{10, 1, 30}, {10, 2, 31}, {10, 3, 32}, {10, 4, 33},
					 {10, 5, 34}, {10, 6, 35}, {10, 7, 36}, {10, 8, 37}};
	uint32_t fwd, drop;
	unsigned int ld0 = link_rx_dropped(0);

	stalled[1] = true;
	rx_burst(0, &f[0], 4);
	k_msleep(20);
	rx_burst(0, &f[4], 4);
	k_msleep(30);
	zassert_equal(ntx, 0, "stalled PHY transmitted");
	stats_delta(&fwd, &drop);
	zassert_equal(drop, 0, "relay dropped %u frames while the TX queue was full", drop);
	zassert_equal(link_rx_dropped(0) - ld0, 0,
		      "pool ran dry: buffers leaked before the stall");

	stalled[1] = false;
	quiesce();

	assert_rules_kept();
	zassert_equal(ntx, 8, "%d of 8 frames transmitted after the stall", ntx);
	for (int i = 0; i < 8; i++) {
		expect_tx(i, 1, 0, &f[i]);
	}
	zassert_equal(nb_free_count(), NB_COUNT, "%u buffers leaked",
		      NB_COUNT - nb_free_count());
	stats_delta(&fwd, &drop);
	zassert_equal(fwd, 8, "forwarded counted %u, want 8", fwd);
	zassert_equal(drop, 0, "dropped counted %u, want 0", drop);
}

/* Prompt: destination port down -> frame dropped (and counted). Link: on
 * -ENETDOWN the caller still owns its reference and must drop it.
 */
ZTEST(relay, test_port_down_drops_without_leak)
{
	static const struct frame f[] = {{4, 1, 16}, {4, 2, 17}, {4, 3, 18}};
	static const struct frame g = {4, 9, 19};
	uint32_t fwd, drop;

	link_phy_carrier(0, false);
	for (int i = 0; i < 4; i++) {
		rx_burst(1, f, ARRAY_SIZE(f));
		quiesce();
	}
	assert_rules_kept();
	zassert_equal(ntx, 0, "frames transmitted on a port that is down");
	zassert_equal(nb_free_count(), NB_COUNT,
		      "%u buffers leaked by frames dropped for a down port",
		      NB_COUNT - nb_free_count());
	stats_delta(&fwd, &drop);
	zassert_equal(drop, 12, "dropped counted %u, want 12", drop);
	zassert_equal(fwd, 0, "forwarded counted %u, want 0", fwd);

	link_phy_carrier(0, true);
	rx_burst(1, &g, 1);
	quiesce();
	assert_rules_kept();
	zassert_equal(ntx, 1, "relay stopped forwarding after the port came back");
	expect_tx(0, 0, 1, &g);
}

/* Prompt: a burst longer than 6 may lose frames (counted as dropped by the
 * relay, or by the link layer when the pool runs dry), but the first 6 must
 * get through, order is kept, every frame is accounted for, and nothing
 * leaks.
 */
ZTEST(relay, test_long_burst_accounting)
{
	static struct frame f[12];
	uint32_t fwd, drop;
	unsigned int ld0;

	for (int i = 0; i < 12; i++) {
		f[i] = (struct frame){6, (uint8_t)(i + 1), (uint16_t)(20 + i)};
	}
	for (int round = 0; round < 3; round++) {
		ntx = 0;
		relay_get_stats(&fwd0, &drop0);
		ld0 = link_rx_dropped(0);
		rx_burst(0, f, ARRAY_SIZE(f));
		quiesce();

		assert_rules_kept();
		zassert_equal(nb_free_count(), NB_COUNT, "%u buffers leaked after a long burst",
			      NB_COUNT - nb_free_count());
		stats_delta(&fwd, &drop);
		unsigned int ld = link_rx_dropped(0) - ld0;

		zassert_equal(fwd + drop + ld, 12,
			      "forwarded %u + dropped %u + link-dropped %u != 12 frames", fwd, drop,
			      ld);
		zassert_equal((uint32_t)ntx, fwd, "%d transmitted but %u counted forwarded", ntx,
			      fwd);
		zassert_true(ntx >= 6, "only %d frames of a 12-frame burst got through", ntx);
		for (int i = 0; i < 6; i++) {
			expect_tx(i, 1, 0, &f[i]);
		}
		for (int i = 1; i < ntx && i < TXLOG_MAX; i++) {
			zassert_true(txlog[i].data[1] > txlog[i - 1].data[1],
				     "frames reordered: seq %u after %u", txlog[i].data[1],
				     txlog[i - 1].data[1]);
		}
	}
}

ZTEST_SUITE(relay, NULL, setup, before, after, NULL);
