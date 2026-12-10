/* Hidden behaviour tests for register-driver-002 (not shown to the model).
 *
 * hw_read32()/hw_write32() are a behavioural model of the FUART0 peripheral
 * from the prompt's datasheet: an 8-entry TX FIFO drained every 87 us, a
 * 16-entry RX FIFO with per-byte PE/FE flags, W1C OVR/BRKF. The model records
 * every breach of the datasheet's rules.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

int fuart_init(void);
int fuart_tx(const uint8_t *buf, size_t len);
int fuart_rx(uint8_t *buf, uint8_t *err, size_t max, bool *overrun);

#define ERR_PARITY 0x01u
#define ERR_FRAMING 0x02u

#define BASE 0x40020000u
#define OFF_DATA 0x00u
#define OFF_STATUS 0x04u
#define OFF_CTRL 0x08u

#define ST_TXFULL BIT(0)
#define ST_TXEMPTY BIT(1)
#define ST_RXNE BIT(2)
#define ST_OVR BIT(3)
#define ST_BRKF BIT(4)
#define ST_RESERVED (~0x1Fu)

#define CTRL_TXEN BIT(0)
#define CTRL_RXEN BIT(1)
#define CTRL_RESERVED 0x0000FFFCu
#define BAUDDIV_PRESET (0x0123u << 16)

#define RX_PE BIT(8)
#define RX_FE BIT(9)

#define TX_DEPTH 8
#define RX_DEPTH 16
#define BYTE_US 87u

static struct {
	uint32_t ctrl;
	uint32_t flags; /* OVR | BRKF */
	uint8_t txq[TX_DEPTH];
	int tx_head, tx_count;
	uint32_t next_drain;
	bool tx_stalled; /* fault injection: line never takes a byte */
	uint8_t sent[512];
	int nsent;
	uint16_t rxq[RX_DEPTH];
	int rx_head, rx_count;
	/* fault injection: entries that arrive after the Nth DATA read */
	int arrive_after_reads;
	uint16_t late[8];
	int nlate;
	int data_reads, data_writes;
	int bad;
	char first_bad[160];
} m;

static uint32_t now_us(void)
{
	return k_cycle_get_32(); /* native_sim: 1 MHz cycle counter */
}

static void violation(const char *fmt, uint32_t a)
{
	if (m.bad++ == 0) {
		snprintf(m.first_bad, sizeof(m.first_bad), fmt, a);
	}
}

static void rx_push(uint16_t entry)
{
	if (m.rx_count == RX_DEPTH) {
		m.flags |= ST_OVR;
		return;
	}
	m.rxq[(m.rx_head + m.rx_count) % RX_DEPTH] = entry;
	m.rx_count++;
}

/* The transmitter takes one byte from the TX FIFO every BYTE_US. */
static void update(void)
{
	uint32_t t = now_us();

	if (m.tx_stalled || !(m.ctrl & CTRL_TXEN)) {
		m.next_drain = t + BYTE_US;
		return;
	}
	while (m.tx_count > 0 && (int32_t)(t - m.next_drain) >= 0) {
		if (m.nsent < (int)sizeof(m.sent)) {
			m.sent[m.nsent++] = m.txq[m.tx_head];
		}
		m.tx_head = (m.tx_head + 1) % TX_DEPTH;
		m.tx_count--;
		m.next_drain += BYTE_US;
	}
	if (m.tx_count == 0) {
		m.next_drain = t + BYTE_US;
	}
}

static bool addr_ok(uintptr_t addr, uint32_t *off)
{
	*off = (uint32_t)(addr - (uintptr_t)BASE);
	if (addr < BASE || *off > OFF_CTRL || (*off & 3u)) {
		violation("access to unimplemented address 0x%08x", (uint32_t)addr);
		return false;
	}
	return true;
}

static uint32_t status(void)
{
	return m.flags | (m.tx_count == TX_DEPTH ? ST_TXFULL : 0) |
	       (m.tx_count == 0 ? ST_TXEMPTY : 0) | (m.rx_count ? ST_RXNE : 0);
}

uint32_t hw_read32(uintptr_t addr)
{
	uint32_t off, v = 0;

	k_busy_wait(1);
	update();
	if (!addr_ok(addr, &off)) {
		return 0;
	}
	switch (off) {
	case OFF_DATA:
		m.data_reads++;
		if (m.rx_count == 0) {
			violation("DATA read while RXNE=0 (read #%u)", (uint32_t)m.data_reads);
			return 0x3A5;
		}
		v = m.rxq[m.rx_head];
		m.rx_head = (m.rx_head + 1) % RX_DEPTH;
		m.rx_count--;
		if (m.nlate && m.data_reads == m.arrive_after_reads) {
			for (int i = 0; i < m.nlate; i++) {
				rx_push(m.late[i]);
			}
			m.nlate = 0;
		}
		break;
	case OFF_STATUS:
		v = status();
		break;
	default:
		v = m.ctrl;
		break;
	}
	return v;
}

void hw_write32(uintptr_t addr, uint32_t val)
{
	uint32_t off;

	k_busy_wait(1);
	update();
	if (!addr_ok(addr, &off)) {
		return;
	}
	switch (off) {
	case OFF_DATA:
		m.data_writes++;
		/* datasheet: DATA bits 31:8 must be written as 0 */
		if (val & ~0xFFu) {
			violation("DATA written with bits 31:8 set: 0x%08x", val);
		}
		/* datasheet: writes while TXEN = 0 are discarded */
		if (!(m.ctrl & CTRL_TXEN)) {
			violation("DATA written while TXEN=0 (0x%02x)", val & 0xFFu);
			return;
		}
		/* datasheet: a write while TXFULL = 1 is discarded */
		if (m.tx_count == TX_DEPTH) {
			violation("DATA written while TXFULL=1: byte 0x%02x lost", val & 0xFFu);
			return;
		}
		if (m.tx_count == 0) {
			m.next_drain = now_us() + BYTE_US;
		}
		m.txq[(m.tx_head + m.tx_count) % TX_DEPTH] = (uint8_t)val;
		m.tx_count++;
		break;
	case OFF_STATUS:
		/* datasheet: reserved STATUS bits are written as 0 */
		if (val & ST_RESERVED) {
			violation("STATUS written with reserved bits set: 0x%08x", val);
		}
		m.flags &= ~(val & (ST_OVR | ST_BRKF)); /* W1C */
		break;
	default:
		/* datasheet: CTRL reserved bits are written as 0 */
		if (val & CTRL_RESERVED) {
			violation("CTRL written with reserved bits set: 0x%08x", val);
		}
		m.ctrl = val & ~CTRL_RESERVED;
		break;
	}
}

static void before(void *f)
{
	ARG_UNUSED(f);
	memset(&m, 0, sizeof(m));
	m.ctrl = BAUDDIV_PRESET;
	zassert_equal(fuart_init(), 0, "fuart_init failed");
}

#define assert_no_violation() \
	zassert_equal(m.bad, 0, "%d datasheet violation(s), first: %s", m.bad, m.first_bad)

/* Wait (simulated time) until the transmitter has sent everything queued. */
static void drain_tx(void)
{
	for (int i = 0; i < 1000 && m.tx_count; i++) {
		k_busy_wait(BYTE_US);
		update();
	}
}

/* Prompt: fuart_init() sets TXEN and RXEN without changing BAUDDIV. */
ZTEST(fuart, test_init_preserves_bauddiv)
{
	assert_no_violation();
	zassert_equal(m.ctrl, BAUDDIV_PRESET | CTRL_TXEN | CTRL_RXEN,
		      "CTRL=0x%08x after fuart_init, want 0x%08x", m.ctrl,
		      BAUDDIV_PRESET | CTRL_TXEN | CTRL_RXEN);
}

/* Prompt: bytes go out in order, DATA written only while TXFULL = 0; a long
 * buffer whose FIFO keeps draining never times out.
 */
ZTEST(fuart, test_tx_long_buffer_in_order)
{
	uint8_t buf[60];

	for (size_t i = 0; i < sizeof(buf); i++) {
		buf[i] = (uint8_t)(0x80u + 7u * i);
	}
	int ret = fuart_tx(buf, sizeof(buf));

	zassert_equal(ret, 0, "fuart_tx returned %d for a draining FIFO", ret);
	assert_no_violation();
	drain_tx();
	zassert_equal(m.nsent, (int)sizeof(buf), "%d bytes transmitted, want %d", m.nsent,
		      (int)sizeof(buf));
	zassert_mem_equal(m.sent, buf, sizeof(buf), "transmitted bytes differ from buffer");
}

/* Prompt: fuart_tx() returns once the last byte is in the FIFO (no waiting for
 * transmission); len == 0 returns 0 without touching DATA.
 */
ZTEST(fuart, test_tx_short_and_empty)
{
	const uint8_t hi[3] = {'h', 'i', '\n'};

	zassert_equal(fuart_tx(hi, 0), 0, "len 0 must return 0");
	zassert_equal(m.data_writes, 0, "len 0 wrote DATA");
	zassert_equal(fuart_tx(hi, 3), 0, "fuart_tx failed");
	zassert_equal(m.data_writes, 3, "%d DATA writes for 3 bytes", m.data_writes);
	assert_no_violation();
	drain_tx();
	zassert_mem_equal(m.sent, hi, 3, "wrong bytes sent");
}

/* Prompt: "if TXFULL stays 1 for 2 ms in a row ... return -ETIMEDOUT; bytes
 * already written stay queued"; allow at least 2 ms, give up within 10 ms.
 */
ZTEST(fuart, test_tx_stalled_line_times_out)
{
	uint8_t buf[20];

	memset(buf, 0x55, sizeof(buf));
	m.tx_stalled = true;

	uint32_t t0 = now_us();
	int ret = fuart_tx(buf, sizeof(buf));
	uint32_t dt = now_us() - t0;

	zassert_equal(ret, -ETIMEDOUT, "fuart_tx returned %d on a stalled line", ret);
	assert_no_violation();
	zassert_equal(m.tx_count, TX_DEPTH, "%d bytes queued, want a full FIFO", m.tx_count);
	/* half the stated 2 ms: tolerates millisecond-granular uptime timeouts */
	zassert_true(dt >= 1000, "gave up after %u us (must allow 2 ms without progress)", dt);
	zassert_true(dt <= 20000, "waited %u us (limit is 10 ms without progress)", dt);
}

/* Prompt: the 2 ms is per stall ("for 2 ms in a row"), not for the whole call. */
ZTEST(fuart, test_tx_slow_line_is_progress)
{
	uint8_t buf[TX_DEPTH + 40];

	for (size_t i = 0; i < sizeof(buf); i++) {
		buf[i] = (uint8_t)i;
	}
	/* 40 bytes beyond the FIFO at 87 us each: ~3.5 ms in total, never 2 ms
	 * without progress.
	 */
	int ret = fuart_tx(buf, sizeof(buf));

	zassert_equal(ret, 0, "fuart_tx returned %d although the FIFO kept draining", ret);
	assert_no_violation();
	drain_tx();
	zassert_equal(m.nsent, (int)sizeof(buf), "%d bytes sent", m.nsent);
	zassert_mem_equal(m.sent, buf, sizeof(buf), "wrong bytes sent");
}

/* Prompt: per-byte flags from the same DATA entry; FUART_ERR_* encoding;
 * return the number of bytes stored; empty FIFO afterwards.
 */
ZTEST(fuart, test_rx_bytes_and_error_flags)
{
	const uint16_t in[] = {0x41, 0x42 | RX_PE, 0x43 | RX_FE, 0x44 | RX_PE | RX_FE, 0x00,
			       0xFF | RX_PE};
	const uint8_t want_err[] = {0, ERR_PARITY, ERR_FRAMING, ERR_PARITY | ERR_FRAMING, 0,
				    ERR_PARITY};
	uint8_t buf[16], err[16];
	bool ovr = true;

	for (size_t i = 0; i < ARRAY_SIZE(in); i++) {
		rx_push(in[i]);
	}
	memset(err, 0xEE, sizeof(err));
	int n = fuart_rx(buf, err, sizeof(buf), &ovr);

	zassert_equal(n, (int)ARRAY_SIZE(in), "fuart_rx returned %d, want %d", n,
		      (int)ARRAY_SIZE(in));
	assert_no_violation();
	for (size_t i = 0; i < ARRAY_SIZE(in); i++) {
		zassert_equal(buf[i], in[i] & 0xFFu, "buf[%u]=0x%02x, want 0x%02x", (unsigned)i,
			      buf[i], in[i] & 0xFFu);
		zassert_equal(err[i], want_err[i], "err[%u]=0x%02x, want 0x%02x", (unsigned)i,
			      err[i], want_err[i]);
	}
	zassert_false(ovr, "overrun reported without OVR");
	zassert_equal(m.rx_count, 0, "RX FIFO not drained");
}

/* Prompt: drain "until it is empty": bytes that arrive during the drain are
 * read too, and DATA is never read while RXNE = 0.
 */
ZTEST(fuart, test_rx_drains_bytes_arriving_meanwhile)
{
	uint8_t buf[16], err[16];
	bool ovr;

	rx_push('a');
	rx_push('b');
	rx_push('c');
	m.late[0] = 'd';
	m.late[1] = 'e' | RX_FE;
	m.nlate = 2;
	m.arrive_after_reads = 2;

	int n = fuart_rx(buf, err, sizeof(buf), &ovr);

	zassert_equal(n, 5, "fuart_rx returned %d, want 5 (2 bytes arrived during the drain)", n);
	assert_no_violation();
	zassert_mem_equal(buf, "abcde", 5, "wrong bytes");
	zassert_equal(err[4], ERR_FRAMING, "err[4]=0x%02x, want FE", err[4]);

	/* an empty FIFO: return 0 without reading DATA */
	int reads = m.data_reads;

	zassert_equal(fuart_rx(buf, err, sizeof(buf), &ovr), 0, "empty FIFO must return 0");
	zassert_equal(m.data_reads, reads, "DATA read with an empty FIFO");
	assert_no_violation();
}

/* Prompt: stop at max; entries beyond max stay in the FIFO for the next call. */
ZTEST(fuart, test_rx_respects_max)
{
	uint8_t buf[16], err[16];
	bool ovr;

	for (int i = 0; i < 10; i++) {
		rx_push((uint16_t)('0' + i));
	}
	memset(buf, 0, sizeof(buf));
	zassert_equal(fuart_rx(buf, err, 4, &ovr), 4, "max 4 not respected");
	zassert_equal(m.rx_count, 6, "%d entries left, want 6", m.rx_count);
	zassert_equal(buf[4], 0, "wrote beyond max");
	zassert_equal(fuart_rx(buf, err, 16, &ovr), 6, "second call did not get the rest");
	zassert_mem_equal(buf, "456789", 6, "wrong bytes on the second call");
	assert_no_violation();
}

/* Prompt: OVR is reported and cleared (and nothing else: BRKF belongs to the
 * line-monitoring code); W1C semantics.
 */
ZTEST(fuart, test_overrun_reported_and_cleared_alone)
{
	uint8_t buf[32], err[32];
	bool ovr = false;

	/* 17 bytes into a 16-entry FIFO: the last one overruns */
	for (int i = 0; i < RX_DEPTH + 1; i++) {
		rx_push((uint16_t)i);
	}
	m.flags |= ST_BRKF;

	int n = fuart_rx(buf, err, sizeof(buf), &ovr);

	zassert_equal(n, RX_DEPTH, "fuart_rx returned %d, want %d", n, RX_DEPTH);
	zassert_true(ovr, "overrun not reported");
	zassert_false(m.flags & ST_OVR, "OVR not cleared");
	zassert_true(m.flags & ST_BRKF, "BRKF (owned by other code) was cleared");
	assert_no_violation();

	zassert_equal(fuart_rx(buf, err, sizeof(buf), &ovr), 0, "FIFO should be empty");
	zassert_false(ovr, "overrun reported twice");
	zassert_true(m.flags & ST_BRKF, "BRKF cleared on the second call");
}

ZTEST_SUITE(fuart, NULL, NULL, before, NULL, NULL);
