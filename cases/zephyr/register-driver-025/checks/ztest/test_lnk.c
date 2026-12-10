/* Hidden behaviour tests for register-driver-025 (not shown to the model).
 *
 * hw_read32()/hw_write32() are implemented here as a model of the LNK
 * controller documented in the file header: W1C STATUS bits, a 4-deep receive
 * FIFO behind RXDATA that advances when RXF is cleared, TXC set when a frame
 * has been sent, and a level-sensitive interrupt line that makes the
 * "platform" call the firmware's lnk_isr() while it is asserted.
 *
 * Hardware events normally come from timers (interrupt context). To make
 * the race in the bug report reproducible, a test can make an event happen
 * at an exact point of the ISR: right after its first STATUS read (TX
 * completes) or right before its second STATUS read in the same invocation
 * (a frame arrives); if the ISR makes no second read the frame arrives just
 * after the ISR returns instead. Both are instants at which real hardware
 * can raise the flag.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <zephyr/irq_offload.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>

int lnk_init(void);
int lnk_send(uint32_t frame);
int lnk_recv(uint32_t *frame, k_timeout_t timeout);
void lnk_isr(void);

#define LNK_BASE 0x40020000u
#define OFF_CTRL 0x00u
#define OFF_STATUS 0x04u
#define OFF_RXDATA 0x08u
#define OFF_TXDATA 0x0Cu

#define CTRL_EN BIT(0)
#define CTRL_RXIE BIT(1)
#define CTRL_TXIE BIT(2)
#define ST_RXF BIT(0)
#define ST_TXC BIT(1)

#define FIFO_BEHIND 3 /* RXDATA + 3 waiting = 4-deep FIFO */
#define MAX_TX 256

static struct {
	uint32_t ctrl;
	uint32_t status;
	uint32_t rxdata;
	uint32_t fifo[FIFO_BEHIND];
	int fifo_n;
	uint32_t overruns;
	bool tx_busy;
	bool manual_tx;      /* TX completes only when a test makes it */
	uint32_t tx_log[MAX_TX];
	int n_tx;
	bool in_isr;
	int isr_status_reads; /* STATUS reads in the current lnk_isr() call */
	bool txc_after_first_read;
	bool rx_before_second_read;
	uint32_t rx_race_frame;
	int bad;
	char first_bad[128];
} m;

static void violation(const char *fmt, uint32_t a)
{
	if (m.bad++ == 0) {
		snprintk(m.first_bad, sizeof(m.first_bad), fmt, a);
	}
}

static bool line_asserted(void)
{
	return ((m.status & ST_RXF) && (m.ctrl & CTRL_RXIE)) ||
	       ((m.status & ST_TXC) && (m.ctrl & CTRL_TXIE));
}

static void rx_arrive(uint32_t frame)
{
	if (!(m.status & ST_RXF)) {
		m.rxdata = frame;
		m.status |= ST_RXF;
	} else if (m.fifo_n < FIFO_BEHIND) {
		m.fifo[m.fifo_n++] = frame;
	} else {
		m.overruns++;
	}
}

static void tx_complete(void)
{
	if (m.tx_busy) {
		m.tx_busy = false;
		m.status |= ST_TXC;
	}
}

/* The interrupt controller: call lnk_isr() while the line is asserted. */
static void service(void)
{
	if (m.in_isr) {
		return;
	}
	for (int i = 0; i < 64 && line_asserted(); i++) {
		m.in_isr = true;
		m.isr_status_reads = 0;
		lnk_isr();
		m.in_isr = false;
		if (m.rx_before_second_read) {
			/* the ISR made no second STATUS read: the frame arrives now */
			m.rx_before_second_read = false;
			rx_arrive(m.rx_race_frame);
		}
	}
}

static void service_offload(const void *p)
{
	ARG_UNUSED(p);
	service();
}

static bool irqs_unlocked(void)
{
	unsigned int key = irq_lock();
	bool unlocked = arch_irq_unlocked(key);

	irq_unlock(key);
	return unlocked;
}

/* Raise the interrupt from thread context if the line is asserted. */
static void kick(void)
{
	if (!k_is_in_isr() && irqs_unlocked() && line_asserted()) {
		irq_offload(service_offload, NULL);
	}
}

static void tx_timer_fn(struct k_timer *t)
{
	ARG_UNUSED(t);
	tx_complete();
	service();
}

K_TIMER_DEFINE(tx_timer, tx_timer_fn, NULL);

static uint32_t reg_off(uintptr_t addr)
{
	uint32_t off = (uint32_t)(addr - LNK_BASE);

	if (addr < LNK_BASE || off > OFF_TXDATA || (off & 3u)) {
		violation("access to unimplemented address 0x%08x", (uint32_t)addr);
		return 0xFFu;
	}
	return off;
}

uint32_t hw_read32(uintptr_t addr)
{
	uint32_t v = 0;

	switch (reg_off(addr)) {
	case OFF_CTRL:
		v = m.ctrl;
		break;
	case OFF_STATUS:
		if (m.in_isr) {
			m.isr_status_reads++;
			if (m.isr_status_reads == 2 && m.rx_before_second_read) {
				m.rx_before_second_read = false;
				rx_arrive(m.rx_race_frame);
			}
		}
		v = m.status;
		if (m.in_isr && m.isr_status_reads == 1 && m.txc_after_first_read && m.tx_busy) {
			m.txc_after_first_read = false;
			tx_complete();
		}
		break;
	case OFF_RXDATA:
		v = m.rxdata;
		break;
	default:
		break; /* TXDATA is write-only */
	}
	return v;
}

void hw_write32(uintptr_t addr, uint32_t val)
{
	switch (reg_off(addr)) {
	case OFF_CTRL:
		if (val & ~(CTRL_EN | CTRL_RXIE | CTRL_TXIE)) {
			violation("CTRL written with reserved bits: 0x%08x", val);
		}
		m.ctrl = val & (CTRL_EN | CTRL_RXIE | CTRL_TXIE);
		break;
	case OFF_STATUS:
		if (val & ~(ST_RXF | ST_TXC)) {
			violation("STATUS written with reserved bits: 0x%08x", val);
		}
		if ((val & ST_RXF) && (m.status & ST_RXF)) {
			m.status &= ~ST_RXF;
			if (m.fifo_n > 0) {
				m.rxdata = m.fifo[0];
				for (int i = 1; i < m.fifo_n; i++) {
					m.fifo[i - 1] = m.fifo[i];
				}
				m.fifo_n--;
				m.status |= ST_RXF;
			}
		}
		if (val & ST_TXC) {
			m.status &= ~ST_TXC;
		}
		break;
	case OFF_TXDATA:
		if (m.tx_busy) {
			violation("TXDATA written while frame 0x%08x was still being sent",
				  m.tx_log[m.n_tx - 1]);
		}
		if (m.n_tx < MAX_TX) {
			m.tx_log[m.n_tx++] = val;
		}
		m.tx_busy = true;
		if (!m.manual_tx) {
			k_timer_start(&tx_timer, K_USEC(200), K_NO_WAIT);
		}
		break;
	case OFF_RXDATA:
		break; /* read-only */
	default:
		return;
	}
	kick();
}

static void reset_model(void *f)
{
	ARG_UNUSED(f);
	k_timer_stop(&tx_timer);
	memset(&m, 0, sizeof(m));
	zassert_equal(lnk_init(), 0, "lnk_init failed");
}

#define assert_no_violation()                                                               \
	zassert_equal(m.bad, 0, "%d register-map violation(s), first: %s", m.bad, m.first_bad)

/* Deliver frames from "the wire" and let the interrupt run. */
static void rx_frames(const uint32_t *f, int n)
{
	unsigned int key = irq_lock();

	for (int i = 0; i < n; i++) {
		rx_arrive(f[i]);
	}
	irq_unlock(key);
	kick();
}

static void expect_rx(const uint32_t *want, int n)
{
	uint32_t got;

	for (int i = 0; i < n; i++) {
		zassert_equal(lnk_recv(&got, K_MSEC(20)), 0,
			      "frame %d (0x%08x) never received", i, want[i]);
		zassert_equal(got, want[i], "frame %d: received 0x%08x, sent 0x%08x", i, got,
			      want[i]);
	}
	zassert_not_equal(lnk_recv(&got, K_MSEC(5)), 0, "extra frame 0x%08x received", got);
	zassert_equal(m.overruns, 0, "receive FIFO overran");
}

/* Header + no regression: lnk_init enables the controller and both interrupts. */
ZTEST(lnk, test_a_init)
{
	zassert_equal(m.ctrl, CTRL_EN | CTRL_RXIE | CTRL_TXIE, "CTRL=0x%08x after lnk_init",
		      m.ctrl);
	assert_no_violation();
}

/* No regression: frames arriving one at a time are received in order. */
ZTEST(lnk, test_b_single_frames)
{
	uint32_t f[10];

	for (int i = 0; i < 10; i++) {
		f[i] = 0xA5000000u + (uint32_t)i;
		rx_frames(&f[i], 1);
	}
	expect_rx(f, 10);
	assert_no_violation();
}

/* No regression: lnk_send transmits the frame and returns 0 once it is sent. */
ZTEST(lnk, test_c_send)
{
	for (int i = 0; i < 10; i++) {
		zassert_equal(lnk_send(0x5A000000u + (uint32_t)i), 0, "send %d failed", i);
	}
	zassert_equal(m.n_tx, 10, "%d frames written to TXDATA, want 10", m.n_tx);
	for (int i = 0; i < 10; i++) {
		zassert_equal(m.tx_log[i], 0x5A000000u + (uint32_t)i, "TXDATA[%d]=0x%08x", i,
			      m.tx_log[i]);
	}
	assert_no_violation();
}

/* No regression: a frame that is never completed times out (10 ms). */
ZTEST(lnk, test_d_send_timeout)
{
	m.manual_tx = true;

	int64_t t0 = k_uptime_get();
	int ret = lnk_send(0x11223344u);
	int64_t dt = k_uptime_get() - t0;

	zassert_equal(ret, -ETIMEDOUT, "lnk_send returned %d without TX completion", ret);
	zassert_true(dt >= 5 && dt <= 50, "timed out after %lld ms (timeout is 10 ms)", dt);

	/* the late completion arrives; the next send must work normally */
	unsigned int key = irq_lock();

	tx_complete();
	irq_unlock(key);
	kick();
	m.manual_tx = false;
	zassert_equal(lnk_send(0x55667788u), 0, "send after a timeout failed");
	assert_no_violation();
}

/*
 * Bug report: in bursts a frame is missing and the next one arrives twice.
 * Header: clearing RXF releases RXDATA and loads the next FIFO frame.
 */
ZTEST(lnk, test_e_burst_of_frames)
{
	static const uint32_t f[] = { 0x00000101u, 0x00000102u, 0x00000103u, 0x00000104u };

	rx_frames(f, 3);
	expect_rx(f, 3);
	rx_frames(f, 4);
	expect_rx(f, 4);
	assert_no_violation();
}

/* A frame arrives while lnk_send() waits; TX completes during that RX interrupt. */
static void rx_during_tx_fn(struct k_timer *t)
{
	ARG_UNUSED(t);
	static uint32_t n;

	m.txc_after_first_read = true;
	rx_arrive(0xC0DE0000u + n++);
	service();
}

K_TIMER_DEFINE(rx_during_tx_timer, rx_during_tx_fn, NULL);

/*
 * Bug report: lnk_send() returned -ETIMEDOUT although the frame went out,
 * only while frames were being received. TX completes right after the RX
 * interrupt has read STATUS: the TXC flag must not be lost.
 */
ZTEST(lnk, test_f_tx_completes_during_rx_interrupt)
{
	uint32_t got;

	m.manual_tx = true;
	for (uint32_t i = 0; i < 20; i++) {
		k_timer_start(&rx_during_tx_timer, K_USEC(100), K_NO_WAIT);
		int ret = lnk_send(0x7E000000u + i);

		zassert_equal(ret, 0, "send %u returned %d: TX completion lost during RX", i, ret);
		zassert_equal(lnk_recv(&got, K_MSEC(20)), 0, "frame received during send %u lost",
			      i);
		zassert_equal(got & 0xFFFF0000u, 0xC0DE0000u, "wrong frame 0x%08x", got);
	}
	assert_no_violation();
}

/*
 * Same race the other way round: a frame arrives while the TX-complete
 * interrupt is being handled. The frame must not be lost.
 */
ZTEST(lnk, test_g_frame_arrives_during_tx_interrupt)
{
	uint32_t got;

	for (uint32_t i = 0; i < 20; i++) {
		m.rx_before_second_read = true;
		m.rx_race_frame = 0xBEEF0000u + i;
		zassert_equal(lnk_send(0x3C000000u + i), 0, "send %u failed", i);
		zassert_equal(lnk_recv(&got, K_MSEC(20)), 0,
			      "frame 0x%08x arriving during the TX interrupt was lost",
			      0xBEEF0000u + i);
		zassert_equal(got, 0xBEEF0000u + i, "received 0x%08x, want 0x%08x", got,
			      0xBEEF0000u + i);
	}
	zassert_not_equal(lnk_recv(&got, K_MSEC(5)), 0, "extra frame 0x%08x received", got);
	assert_no_violation();
}

ZTEST_SUITE(lnk, NULL, NULL, reset_model, NULL, NULL);
