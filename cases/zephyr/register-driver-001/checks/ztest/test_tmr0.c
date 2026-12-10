/* Hidden behaviour tests for register-driver-001 (not shown to the model).
 *
 * The platform accessors hw_read32()/hw_write32() are implemented here as a
 * behavioural model of the TMR0 peripheral from the prompt's datasheet. The
 * model records every access and every breach of the datasheet's programming
 * rules; the tests drive the driver's interface and inspect the model.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* The driver interface named by the prompt. */
int tmr_configure(int mode, uint32_t divider, uint32_t load);
int tmr_start(void);
int tmr_stop(void);
uint32_t tmr_read(void);
bool tmr_take_overflow(void);

#define TMR0_BASE 0x40010000u
#define OFF_CTRL 0x00u
#define OFF_LOAD 0x04u
#define OFF_CNT 0x08u
#define OFF_STATUS 0x0Cu

#define CTRL_EN BIT(0)
#define CTRL_MODE_MASK (0x3u << 1)
#define CTRL_IRQEN BIT(3)
#define CTRL_PRESC_MASK (0xFFu << 8)
#define CTRL_DBGFRZ BIT(16)
#define CTRL_RESERVED (0xF0u | 0xFFFE0000u)
#define CTRL_CONFIG (CTRL_MODE_MASK | CTRL_PRESC_MASK)

#define ST_OVF BIT(0)
#define ST_CMPF BIT(1)
#define ST_ACTIVE BIT(8)
#define ST_RESERVED (~(ST_OVF | ST_CMPF | ST_ACTIVE))

#define ACTIVE_TAIL_US 50u

enum { MODE_FREE = 0, MODE_PERIODIC = 1, MODE_ONE_SHOT = 2 };

static struct {
	uint32_t ctrl;
	uint32_t load;
	uint32_t cnt;
	uint32_t flags;      /* OVF | CMPF */
	uint32_t en_start;   /* µs timestamp of the EN rising edge */
	uint32_t wraps_seen;
	uint32_t active_until;
	bool active_tail;    /* ACTIVE still 1 after EN was cleared */
	bool active_stuck;   /* fault injection: ACTIVE never clears */
	bool ovf_after_status_read; /* fault injection: OVF sets right after a STATUS read */
	uint32_t last_cnt_read;
	int cnt_reads;
	int writes;
	int load_writes;
	int bad;
	char first_bad[160];
} m;

static uint32_t now_us(void)
{
	/* native_sim: 1 MHz hardware cycle counter */
	return k_cycle_get_32();
}

static void violation(const char *fmt, uint32_t a, uint32_t b)
{
	if (m.bad++ == 0) {
		snprintf(m.first_bad, sizeof(m.first_bad), fmt, a, b);
	}
}

static uint32_t presc(void)
{
	return (m.ctrl & CTRL_PRESC_MASK) >> 8;
}

static uint32_t mode(void)
{
	return (m.ctrl & CTRL_MODE_MASK) >> 1;
}

static bool active(void)
{
	if (m.active_stuck || (m.ctrl & CTRL_EN)) {
		return true;
	}
	return m.active_tail && (int32_t)(m.active_until - now_us()) > 0;
}

static void stop_counter(void)
{
	m.ctrl &= ~CTRL_EN;
	m.active_tail = true;
	m.active_until = now_us() + ACTIVE_TAIL_US;
}

/* Advance the counter to the current simulated time. */
static void update(void)
{
	if (!(m.ctrl & CTRL_EN)) {
		return;
	}
	uint64_t ticks = (uint32_t)(now_us() - m.en_start) / (presc() + 1u);

	switch (mode()) {
	case MODE_FREE:
		m.cnt = (uint32_t)ticks;
		break;
	case MODE_PERIODIC: {
		uint64_t period = (uint64_t)m.load + 1u;
		uint32_t wraps = (uint32_t)(ticks / period);

		if (wraps > m.wraps_seen) {
			m.flags |= ST_OVF;
			m.wraps_seen = wraps;
		}
		m.cnt = (uint32_t)(ticks % period);
		break;
	}
	default: /* one-shot */
		if (ticks > m.load) {
			m.cnt = m.load;
			m.flags |= ST_OVF;
			stop_counter();
		} else {
			m.cnt = (uint32_t)ticks;
		}
		break;
	}
}

static uint32_t reg_offset(uintptr_t addr, bool *ok)
{
	uintptr_t off = addr - (uintptr_t)TMR0_BASE;

	*ok = addr >= TMR0_BASE && off <= OFF_STATUS && (off & 3u) == 0;
	if (!*ok) {
		violation("access to unimplemented address 0x%08x%.0u", (uint32_t)addr, 0);
	}
	return (uint32_t)off;
}

uint32_t hw_read32(uintptr_t addr)
{
	bool ok;
	uint32_t off = reg_offset(addr, &ok);
	uint32_t v = 0;

	k_busy_wait(1);
	update();
	if (!ok) {
		return 0;
	}
	switch (off) {
	case OFF_CTRL:
		v = m.ctrl;
		break;
	case OFF_LOAD:
		v = m.load;
		break;
	case OFF_CNT:
		v = m.cnt;
		m.last_cnt_read = v;
		m.cnt_reads++;
		break;
	default:
		v = m.flags | (active() ? ST_ACTIVE : 0);
		if (m.ovf_after_status_read) {
			m.ovf_after_status_read = false;
			m.flags |= ST_OVF;
		}
		break;
	}
	return v;
}

void hw_write32(uintptr_t addr, uint32_t val)
{
	bool ok;
	uint32_t off = reg_offset(addr, &ok);

	k_busy_wait(1);
	update();
	if (!ok) {
		return;
	}
	m.writes++;
	switch (off) {
	case OFF_CTRL: {
		uint32_t old = m.ctrl;
		uint32_t changed = (old ^ val) & CTRL_CONFIG;

		/* datasheet: reserved CTRL bits must be written as 0 */
		if (val & CTRL_RESERVED) {
			violation("CTRL written with reserved bits set: 0x%08x%.0u", val, 0);
		}
		/* datasheet: MODE = 0b11 must never be written */
		if (((val & CTRL_MODE_MASK) >> 1) == 3u) {
			violation("CTRL.MODE written as reserved 0b11 (CTRL=0x%08x)%.0u", val, 0);
		}
		/* rule 1: MODE/PRESC only while EN = 0 and ACTIVE = 0 */
		if (changed && ((old & CTRL_EN) || active())) {
			violation("MODE/PRESC changed while EN=%u or ACTIVE=1 (CTRL write 0x%08x)",
				  old & CTRL_EN, val);
		}
		/* rule 2: EN never set in the same write that changes MODE/PRESC */
		if (changed && (val & CTRL_EN) && !(old & CTRL_EN)) {
			violation("EN set in the same write that changed MODE/PRESC (0x%08x -> 0x%08x)",
				  old, val);
		}
		m.ctrl = val & ~CTRL_RESERVED;
		if ((val & CTRL_EN) && !(old & CTRL_EN)) {
			m.en_start = now_us();
			m.wraps_seen = 0;
			m.cnt = 0;
			m.active_tail = false;
		} else if (!(val & CTRL_EN) && (old & CTRL_EN)) {
			m.ctrl |= CTRL_EN; /* stop_counter() clears it and starts the tail */
			stop_counter();
		}
		break;
	}
	case OFF_LOAD:
		m.load_writes++;
		/* rule 1: LOAD only while EN = 0 and ACTIVE = 0 */
		if ((m.ctrl & CTRL_EN) || active()) {
			violation("LOAD written (0x%08x) while EN=%u or ACTIVE=1", val,
				  m.ctrl & CTRL_EN);
		}
		m.load = val;
		break;
	case OFF_CNT:
		break; /* read-only, writes ignored */
	default:
		/* datasheet: reserved STATUS bits are written as 0 */
		if (val & ST_RESERVED) {
			violation("STATUS written with reserved bits set: 0x%08x%.0u", val, 0);
		}
		m.flags &= ~(val & (ST_OVF | ST_CMPF)); /* W1C */
		break;
	}
}

/* Put the model in a running state without going through the driver. */
static void model_running(uint32_t ctrl_bits, uint32_t load)
{
	m.ctrl = ctrl_bits | CTRL_EN;
	m.load = load;
	m.en_start = now_us();
	m.wraps_seen = 0;
	m.active_tail = false;
}

static void reset_model(void *f)
{
	ARG_UNUSED(f);
	memset(&m, 0, sizeof(m));
}

#define assert_no_violation() \
	zassert_equal(m.bad, 0, "%d datasheet violation(s), first: %s", m.bad, m.first_bad)

/* Prompt: "program MODE, PRESC and LOAD"; rule 3: preserve IRQEN and DBGFRZ;
 * "Leave the counter stopped". PRESC = divider - 1 from "1 MHz / (PRESC + 1)".
 */
ZTEST(tmr0, test_configure_fields_and_owned_bits)
{
	m.ctrl = CTRL_IRQEN | CTRL_DBGFRZ;

	zassert_equal(tmr_configure(MODE_PERIODIC, 8, 999), 0, "tmr_configure failed");
	assert_no_violation();
	zassert_equal(mode(), MODE_PERIODIC, "MODE=%u, want periodic (1)", mode());
	zassert_equal(presc(), 7, "PRESC=%u for divider 8, want 7", presc());
	zassert_equal(m.load, 999, "LOAD=%u, want 999", m.load);
	zassert_true(m.ctrl & CTRL_IRQEN, "IRQEN was cleared (CTRL=0x%08x)", m.ctrl);
	zassert_true(m.ctrl & CTRL_DBGFRZ, "DBGFRZ was cleared (CTRL=0x%08x)", m.ctrl);
	zassert_false(m.ctrl & CTRL_EN, "tmr_configure must leave the counter stopped");
}

/* Prompt: divider range 1..256; invalid mode/divider -> -EINVAL without writing. */
ZTEST(tmr0, test_divider_range_and_invalid_arguments)
{
	zassert_equal(tmr_configure(MODE_ONE_SHOT, 1, 5), 0, "divider 1 rejected");
	zassert_equal(presc(), 0, "PRESC=%u for divider 1, want 0", presc());
	zassert_equal(mode(), MODE_ONE_SHOT, "MODE=%u, want one-shot (2)", mode());
	zassert_equal(tmr_configure(MODE_FREE, 256, 0), 0, "divider 256 rejected");
	zassert_equal(presc(), 255, "PRESC=%u for divider 256, want 255", presc());
	assert_no_violation();

	m.ctrl = CTRL_IRQEN | (3u << 8);
	m.load = 77;
	m.writes = 0;
	zassert_equal(tmr_configure(MODE_PERIODIC, 0, 10), -EINVAL, "divider 0 accepted");
	zassert_equal(tmr_configure(MODE_PERIODIC, 257, 10), -EINVAL, "divider 257 accepted");
	zassert_equal(tmr_configure(3, 4, 10), -EINVAL, "mode 3 accepted");
	zassert_equal(m.writes, 0, "%d register write(s) on an -EINVAL path", m.writes);
	assert_no_violation();
}

/* Prompt: "if the counter is running, stop it first (clear EN, then wait for
 * ACTIVE to read 0); then program MODE, PRESC and LOAD"; rule 1.
 */
ZTEST(tmr0, test_configure_while_running_stops_and_waits)
{
	model_running(CTRL_IRQEN | CTRL_DBGFRZ | (MODE_PERIODIC << 1) | (9u << 8), 1234);
	k_busy_wait(200);

	zassert_equal(tmr_configure(MODE_FREE, 2, 0), 0, "tmr_configure failed");
	assert_no_violation();
	zassert_false(m.ctrl & CTRL_EN, "counter left running");
	zassert_equal(mode(), MODE_FREE, "MODE=%u, want free-running (0)", mode());
	zassert_equal(presc(), 1, "PRESC=%u for divider 2, want 1", presc());
	zassert_equal(m.load, 0, "LOAD=%u, want 0 (load is written in every mode)", m.load);
	zassert_true((m.ctrl & (CTRL_IRQEN | CTRL_DBGFRZ)) == (CTRL_IRQEN | CTRL_DBGFRZ),
		     "IRQEN/DBGFRZ not preserved (CTRL=0x%08x)", m.ctrl);
}

/* Rule 2: EN in its own write after the configuration; tmr_start() changes no
 * other bit; rule 3: owned bits changed by other software between calls are
 * preserved (no cached CTRL copy).
 */
ZTEST(tmr0, test_start_stop_preserve_live_bits)
{
	zassert_equal(tmr_configure(MODE_PERIODIC, 4, 500), 0, "tmr_configure failed");
	uint32_t cfg = m.ctrl;

	/* other software enables the interrupt and the debug freeze */
	m.ctrl |= CTRL_IRQEN | CTRL_DBGFRZ;
	zassert_equal(tmr_start(), 0, "tmr_start failed");
	assert_no_violation();
	zassert_true(m.ctrl & CTRL_EN, "EN not set");
	zassert_equal(m.ctrl & CTRL_CONFIG, cfg & CTRL_CONFIG, "tmr_start changed MODE/PRESC");
	zassert_true((m.ctrl & (CTRL_IRQEN | CTRL_DBGFRZ)) == (CTRL_IRQEN | CTRL_DBGFRZ),
		     "tmr_start lost IRQEN/DBGFRZ set by other software (CTRL=0x%08x)", m.ctrl);

	/* the debug agent drops DBGFRZ while the counter runs */
	m.ctrl &= ~CTRL_DBGFRZ;
	zassert_equal(tmr_stop(), 0, "tmr_stop failed");
	assert_no_violation();
	zassert_false(m.ctrl & CTRL_EN, "EN still set after tmr_stop");
	zassert_false(m.ctrl & CTRL_DBGFRZ, "tmr_stop restored a stale DBGFRZ (CTRL=0x%08x)",
		      m.ctrl);
	zassert_true(m.ctrl & CTRL_IRQEN, "tmr_stop cleared IRQEN");
	zassert_equal(m.ctrl & CTRL_CONFIG, cfg & CTRL_CONFIG, "tmr_stop changed MODE/PRESC");
}

/* Prompt: tmr_stop() "then wait until ACTIVE reads 0". */
ZTEST(tmr0, test_stop_returns_after_active_clears)
{
	model_running(CTRL_IRQEN, 0);
	k_busy_wait(100);

	zassert_equal(tmr_stop(), 0, "tmr_stop failed");
	zassert_false(active(), "tmr_stop returned while ACTIVE was still 1");
	assert_no_violation();
}

/* Rule 5 + prompt: bounded wait (at least 2 ms, at most 10 ms) then
 * -ETIMEDOUT; tmr_configure must not write the configuration after a timeout.
 */
ZTEST(tmr0, test_stuck_active_times_out)
{
	model_running(CTRL_IRQEN | (MODE_PERIODIC << 1) | (4u << 8), 321);
	m.active_stuck = true;

	uint32_t t0 = now_us();
	int ret = tmr_stop();
	uint32_t dt = now_us() - t0;

	zassert_equal(ret, -ETIMEDOUT, "tmr_stop returned %d with ACTIVE stuck at 1", ret);
	/* half the stated 2 ms: tolerates millisecond-granular uptime timeouts */
	zassert_true(dt >= 1000, "tmr_stop gave up after %u us (must allow at least 2 ms)", dt);
	zassert_true(dt <= 20000, "tmr_stop waited %u us (limit is 10 ms)", dt);

	m.load_writes = 0;
	t0 = now_us();
	ret = tmr_configure(MODE_FREE, 16, 0);
	dt = now_us() - t0;
	zassert_equal(ret, -ETIMEDOUT, "tmr_configure returned %d with ACTIVE stuck at 1", ret);
	zassert_true(dt <= 20000, "tmr_configure waited %u us (limit is 10 ms)", dt);
	zassert_equal(m.load_writes, 0, "LOAD written after the wait timed out");
	zassert_equal(mode(), MODE_PERIODIC, "MODE changed after the wait timed out");
	zassert_equal(presc(), 4, "PRESC changed after the wait timed out");
}

/* Prompt: tmr_take_overflow() clears OVF (only OVF); CMPF belongs to another
 * driver (W1C semantics: writing 1 clears).
 */
ZTEST(tmr0, test_take_overflow_clears_only_ovf)
{
	m.flags = ST_OVF | ST_CMPF;

	zassert_true(tmr_take_overflow(), "pending OVF not reported");
	zassert_false(m.flags & ST_OVF, "OVF not cleared");
	zassert_true(m.flags & ST_CMPF, "CMPF (owned by another driver) was cleared");
	zassert_false(tmr_take_overflow(), "OVF reported twice");
	zassert_true(m.flags & ST_CMPF, "CMPF was cleared on the second call");
	assert_no_violation();
}

/* Prompt: "An overflow that happens after the function has read STATUS must
 * not be lost: it must be reported by the next call."
 */
ZTEST(tmr0, test_overflow_after_read_not_lost)
{
	m.flags = ST_CMPF;
	m.ovf_after_status_read = true;

	zassert_false(tmr_take_overflow(), "OVF reported although STATUS read showed it clear");
	zassert_true(tmr_take_overflow(), "overflow that arrived after the STATUS read was lost");
	zassert_true(m.flags & ST_CMPF, "CMPF was cleared");
	assert_no_violation();
}

/* End to end: a periodic counter overflows, tmr_read() returns CNT. */
ZTEST(tmr0, test_periodic_run_read_and_overflow)
{
	zassert_equal(tmr_configure(MODE_PERIODIC, 1, 99), 0, "tmr_configure failed");
	zassert_equal(tmr_start(), 0, "tmr_start failed");
	k_busy_wait(350);

	int reads = m.cnt_reads;
	uint32_t v = tmr_read();

	zassert_true(m.cnt_reads > reads, "tmr_read did not read CNT");
	zassert_equal(v, m.last_cnt_read, "tmr_read returned %u, CNT read %u", v,
		      m.last_cnt_read);
	zassert_true(v <= 99, "CNT %u out of range", v);
	zassert_true(tmr_take_overflow(), "periodic overflow not reported");
	zassert_equal(tmr_stop(), 0, "tmr_stop failed");
	assert_no_violation();
}

ZTEST_SUITE(tmr0, NULL, NULL, reset_model, NULL, NULL);
