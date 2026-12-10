/* Hidden behaviour tests for register-driver-003 (not shown to the model).
 *
 * hw_read32()/hw_write32() are a behavioural model of the I2CM0 controller
 * from the prompt's datasheet, with one slave (24Cxx-style memory at 0x50:
 * the first data byte of a write sets the address pointer, later bytes are
 * stored, reads return successive bytes). The model logs bus events and
 * records every breach of the datasheet's programming rules.
 *
 * Bus event log: S START, R repeated START, P STOP, a address ACKed,
 * x address NACKed, w data ACKed, k data NACKed, r byte read + ACK sent,
 * n byte read + NACK sent, L arbitration lost.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

int i2cm_write(uint8_t addr, const uint8_t *data, size_t len);
int i2cm_write_read(uint8_t addr, const uint8_t *wdata, size_t wlen, uint8_t *rdata,
		    size_t rlen);

#define BASE 0x40030000u
#define OFF_TXR 0x00u
#define OFF_RXR 0x04u
#define OFF_CMD 0x08u
#define OFF_STAT 0x0Cu

#define CMD_STA BIT(0)
#define CMD_STO BIT(1)
#define CMD_WR BIT(2)
#define CMD_RD BIT(3)
#define CMD_NACK BIT(4)

#define ST_TIP BIT(0)
#define ST_RXACK BIT(1)
#define ST_BUSY BIT(2)
#define ST_AL BIT(3)

#define SLAVE 0x50u
#define CMD_US 25u

enum phase { PH_NONE, PH_NACKED, PH_WRITE, PH_READ, PH_READ_DONE };

static struct {
	uint32_t txr, rxr;
	bool txr_fresh;
	bool rxack, al;
	bool held;       /* this controller holds the bus */
	bool other_busy; /* another master holds the bus */
	enum phase phase;
	uint32_t tip_until;
	bool tip_pending;
	bool tip_stuck;    /* fault injection: TIP never clears once a command starts */
	int al_at_cmd;     /* fault injection: lose arbitration on command N */
	int nack_data_at;  /* fault injection: slave NACKs data byte N of a write */
	int data_idx;
	uint8_t mem[256];
	uint8_t ptr;
	int cmds, writes;
	char log[96];
	int nlog;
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

static bool tip(void)
{
	return m.tip_pending && (m.tip_stuck || (int32_t)(m.tip_until - now_us()) > 0);
}

static void ev(char c)
{
	/* I2C-bus spec (UM10204 3.1.6): a master-receiver signals the end of the
	 * transfer by NACKing the last byte before STOP / repeated START.
	 */
	if ((c == 'P' || c == 'R') && m.nlog > 0 && m.log[m.nlog - 1] == 'r') {
		violation("last byte read was ACKed before %c (must be NACKed)", (uint32_t)c);
	}
	if (m.nlog < (int)sizeof(m.log) - 1) {
		m.log[m.nlog++] = c;
		m.log[m.nlog] = '\0';
	}
}

static bool addr_ok(uintptr_t addr, uint32_t *off)
{
	*off = (uint32_t)(addr - (uintptr_t)BASE);
	if (addr < BASE || *off > OFF_STAT || (*off & 3u)) {
		violation("access to unimplemented address 0x%08x", (uint32_t)addr);
		return false;
	}
	return true;
}

static void stop(void)
{
	ev('P');
	m.held = false;
	m.phase = PH_NONE;
}

static void command(uint32_t v)
{
	bool sta = v & CMD_STA, sto = v & CMD_STO, wr = v & CMD_WR, rd = v & CMD_RD;
	bool nack = v & CMD_NACK;

	/* rule 1: CMD only while TIP = 0 */
	if (tip()) {
		violation("CMD 0x%02x written while TIP=1", v);
		return;
	}
	/* datasheet: CMD bits 31:5 written as 0; one of WR/RD; STA only with WR;
	 * NACK only with RD
	 */
	if ((v & ~0x1Fu) || (wr && rd) || (sta && !wr) || (nack && !rd) || (!wr && !rd && !sto)) {
		violation("invalid CMD value 0x%08x", v);
		return;
	}
	m.cmds++;
	m.tip_pending = true;
	m.tip_until = now_us() + CMD_US;

	if (!wr && !rd) { /* STOP-only */
		if (m.held) {
			stop();
		} else if (m.other_busy) {
			violation("STOP written while another master owns the bus (CMD 0x%02x)", v);
		}
		return;
	}
	if (m.al_at_cmd == m.cmds) {
		m.al = true;
		m.rxack = true; /* meaningless after AL */
		m.held = false;
		m.other_busy = true;
		m.phase = PH_NONE;
		ev('L');
		return;
	}
	if (sta) {
		if (m.held) {
			ev('R');
		} else if (m.other_busy) {
			violation("START while another master holds the bus (CMD 0x%02x)", v);
			return;
		} else {
			ev('S');
			m.held = true;
		}
	} else if (!m.held) {
		violation("transfer command 0x%02x without holding the bus", v);
		return;
	}

	if (wr) {
		/* rule 1: TXR written before the WR command that sends it */
		if (!m.txr_fresh) {
			violation("WR command without a new TXR value (TXR=0x%02x)", m.txr);
		}
		m.txr_fresh = false;
		if (sta) {
			if ((m.txr >> 1) == SLAVE) {
				m.rxack = false;
				m.phase = (m.txr & 1u) ? PH_READ : PH_WRITE;
				m.data_idx = 0;
				ev('a');
			} else {
				m.rxack = true;
				m.phase = PH_NACKED;
				ev('x');
			}
		} else if (m.phase != PH_WRITE) {
			violation("data byte 0x%02x written after a NACK or in read mode", m.txr);
		} else {
			m.data_idx++;
			if (m.data_idx == m.nack_data_at) {
				m.rxack = true;
				m.phase = PH_NACKED;
				ev('k');
			} else {
				m.rxack = false;
				if (m.data_idx == 1) {
					m.ptr = (uint8_t)m.txr;
				} else {
					m.mem[m.ptr++] = (uint8_t)m.txr;
				}
				ev('w');
			}
		}
	} else { /* rd */
		if (m.phase != PH_READ) {
			violation("RD command in a phase that cannot read (CMD 0x%02x)", v);
			return;
		}
		m.rxr = m.mem[m.ptr++];
		ev(nack ? 'n' : 'r');
		if (nack) {
			m.phase = PH_READ_DONE;
		}
	}
	if (sto && m.held) {
		stop();
	}
}

uint32_t hw_read32(uintptr_t addr)
{
	uint32_t off;

	k_busy_wait(1);
	if (!addr_ok(addr, &off)) {
		return 0;
	}
	switch (off) {
	case OFF_RXR:
		/* datasheet: RXR valid only once TIP = 0 */
		if (tip()) {
			violation("RXR read while TIP=1 (log %u)", (uint32_t)m.nlog);
		}
		return m.rxr;
	case OFF_STAT:
		return (tip() ? ST_TIP : 0) | (m.rxack ? ST_RXACK : 0) |
		       ((m.held || m.other_busy) ? ST_BUSY : 0) | (m.al ? ST_AL : 0);
	default:
		return 0; /* write-only registers */
	}
}

void hw_write32(uintptr_t addr, uint32_t val)
{
	uint32_t off;

	k_busy_wait(1);
	if (!addr_ok(addr, &off)) {
		return;
	}
	m.writes++;
	switch (off) {
	case OFF_TXR:
		/* rule 1: TXR only while TIP = 0; datasheet: bits 31:8 written as 0 */
		if (tip()) {
			violation("TXR written while TIP=1 (0x%02x)", val);
		}
		if (val & ~0xFFu) {
			violation("TXR written with bits 31:8 set: 0x%08x", val);
		}
		m.txr = val & 0xFFu;
		m.txr_fresh = true;
		break;
	case OFF_CMD:
		command(val);
		break;
	case OFF_STAT:
		if (val & ~0xFu) {
			violation("STAT written with reserved bits set: 0x%08x", val);
		}
		if (val & ST_AL) {
			m.al = false; /* W1C */
		}
		break;
	default:
		break; /* RXR is read-only */
	}
}

static void before(void *f)
{
	ARG_UNUSED(f);
	memset(&m, 0, sizeof(m));
}

#define assert_no_violation() \
	zassert_equal(m.bad, 0, "%d datasheet violation(s), first: %s", m.bad, m.first_bad)
#define assert_log(want) \
	zassert_equal(strcmp(m.log, want), 0, "bus sequence \"%s\", want \"%s\"", m.log, want)

/* i2cm_write(): START, address+W, data, STOP (UM10204 7-bit addressing). */
ZTEST(i2cm, test_write_sequence_and_data)
{
	const uint8_t d[] = {0x20, 0xA1, 0xB2, 0xC3};

	zassert_equal(i2cm_write(SLAVE, d, sizeof(d)), 0, "i2cm_write failed");
	assert_no_violation();
	assert_log("SawwwwP");
	zassert_false(m.held, "bus not released");
	zassert_equal(m.mem[0x20], 0xA1, "byte 1 not stored");
	zassert_equal(m.mem[0x21], 0xB2, "byte 2 not stored");
	zassert_equal(m.mem[0x22], 0xC3, "byte 3 not stored");
}

/* Prompt: len 0 is an address-only probe; address NACK -> STOP, -ENXIO. */
ZTEST(i2cm, test_probe_present_and_absent)
{
	zassert_equal(i2cm_write(SLAVE, NULL, 0), 0, "probe of a present slave failed");
	assert_log("SaP");
	m.nlog = 0;
	m.log[0] = '\0';
	zassert_equal(i2cm_write(0x2A, NULL, 0), -ENXIO, "probe of an absent slave");
	assert_log("SxP");
	assert_no_violation();
}

/* Prompt: write phase, repeated START (no STOP between), read phase, STOP;
 * UM10204: the master-receiver ACKs every byte but NACKs the last one.
 */
ZTEST(i2cm, test_write_read_repeated_start)
{
	const uint8_t reg = 0x40;
	uint8_t buf[4] = {0};

	m.mem[0x40] = 0x11;
	m.mem[0x41] = 0x22;
	m.mem[0x42] = 0x33;
	m.mem[0x43] = 0x44;
	zassert_equal(i2cm_write_read(SLAVE, &reg, 1, buf, 4), 0, "i2cm_write_read failed");
	assert_no_violation();
	assert_log("SawRarrrnP");
	zassert_false(m.held, "bus not released");
	zassert_equal(buf[0], 0x11, "rdata[0]=0x%02x", buf[0]);
	zassert_equal(buf[1], 0x22, "rdata[1]=0x%02x", buf[1]);
	zassert_equal(buf[2], 0x33, "rdata[2]=0x%02x", buf[2]);
	zassert_equal(buf[3], 0x44, "rdata[3]=0x%02x", buf[3]);
}

/* rlen == 1: the only byte is also the last one, so it is NACKed. */
ZTEST(i2cm, test_write_read_single_byte)
{
	const uint8_t w[2] = {0x07, 0x5A};
	uint8_t b = 0;

	m.mem[0x07] = 0x99;
	zassert_equal(i2cm_write_read(SLAVE, w, 1, &b, 1), 0, "i2cm_write_read failed");
	assert_no_violation();
	assert_log("SawRanP");
	zassert_equal(b, 0x99, "read 0x%02x, want 0x99", b);
}

/* Rule 4: address NACK -> STOP and -ENXIO; nothing else is sent. */
ZTEST(i2cm, test_address_nack)
{
	const uint8_t d[] = {0x01, 0x02};
	uint8_t buf[2];

	zassert_equal(i2cm_write(0x51, d, sizeof(d)), -ENXIO, "address NACK on write");
	assert_log("SxP");
	m.nlog = 0;
	m.log[0] = '\0';
	zassert_equal(i2cm_write_read(0x3C, d, 1, buf, 2), -ENXIO,
		      "address NACK on write_read");
	assert_log("SxP");
	zassert_false(m.held, "bus not released after a NACK");
	assert_no_violation();
}

/* Rule 4: data NACK -> STOP and -EIO, including a NACK on the last byte. */
ZTEST(i2cm, test_data_nack)
{
	const uint8_t d[] = {0x10, 0x01, 0x02, 0x03};

	m.nack_data_at = 2;
	zassert_equal(i2cm_write(SLAVE, d, sizeof(d)), -EIO, "data NACK in the middle");
	assert_log("SawkP");
	zassert_false(m.held, "bus not released after a data NACK");

	m.nlog = 0;
	m.log[0] = '\0';
	m.nack_data_at = 3;
	zassert_equal(i2cm_write(SLAVE, d, 3), -EIO, "data NACK on the last byte");
	assert_log("SawwkP");
	zassert_false(m.held, "bus not released after a data NACK");

	m.nlog = 0;
	m.log[0] = '\0';
	m.nack_data_at = 1;
	uint8_t buf[2];

	zassert_equal(i2cm_write_read(SLAVE, d, 1, buf, 2), -EIO, "data NACK in write_read");
	assert_log("SakP");
	assert_no_violation();
}

/* Rule 3: AL -> clear AL, no further command (no STOP), -EAGAIN. */
ZTEST(i2cm, test_arbitration_lost_on_address)
{
	const uint8_t d[] = {0x10, 0x01};

	m.al_at_cmd = 1;
	zassert_equal(i2cm_write(SLAVE, d, sizeof(d)), -EAGAIN, "arbitration loss");
	assert_no_violation();
	zassert_equal(m.cmds, 1, "%d commands written; none allowed after AL", m.cmds);
	zassert_false(m.al, "AL not cleared");
}

/* Rule 3 applies after RD commands too. */
ZTEST(i2cm, test_arbitration_lost_during_read)
{
	const uint8_t reg = 0x40;
	uint8_t buf[3];

	m.al_at_cmd = 4; /* addr+W, reg, addr+R, first RD */
	zassert_equal(i2cm_write_read(SLAVE, &reg, 1, buf, 3), -EAGAIN, "arbitration loss");
	assert_no_violation();
	zassert_equal(m.cmds, 4, "%d commands written; none allowed after AL", m.cmds);
	zassert_false(m.al, "AL not cleared");
}

/* Rule 6: BUSY before the transaction -> -EBUSY, no register written. */
ZTEST(i2cm, test_bus_busy)
{
	const uint8_t d[] = {0x10, 0x01};
	uint8_t buf[1];

	m.other_busy = true;
	zassert_equal(i2cm_write(SLAVE, d, sizeof(d)), -EBUSY, "busy bus on write");
	zassert_equal(i2cm_write_read(SLAVE, d, 1, buf, 1), -EBUSY, "busy bus on write_read");
	zassert_equal(m.writes, 0, "%d register writes on a busy bus", m.writes);
	assert_no_violation();
}

/* Rule 2: bounded wait (>= 2 ms, <= 10 ms), -ETIMEDOUT, no further command. */
ZTEST(i2cm, test_tip_stuck_times_out)
{
	const uint8_t d[] = {0x10, 0x01};

	m.tip_stuck = true;
	uint32_t t0 = now_us();
	int ret = i2cm_write(SLAVE, d, sizeof(d));
	uint32_t dt = now_us() - t0;

	zassert_equal(ret, -ETIMEDOUT, "returned %d with TIP stuck", ret);
	zassert_equal(m.cmds, 1, "%d commands written after the stuck one", m.cmds);
	/* half the stated 2 ms: tolerates millisecond-granular uptime timeouts */
	zassert_true(dt >= 1000, "gave up after %u us (must allow at least 2 ms)", dt);
	zassert_true(dt <= 25000, "waited %u us (limit is 10 ms)", dt);
	assert_no_violation();
}

/* Prompt: addr > 0x7F, wlen 0 or rlen 0 -> -EINVAL without writing. */
ZTEST(i2cm, test_invalid_arguments)
{
	const uint8_t d[] = {0x10};
	uint8_t buf[1];

	zassert_equal(i2cm_write(0x80, d, 1), -EINVAL, "addr 0x80 accepted");
	zassert_equal(i2cm_write_read(0xA0, d, 1, buf, 1), -EINVAL, "addr 0xA0 accepted");
	zassert_equal(i2cm_write_read(SLAVE, d, 0, buf, 1), -EINVAL, "wlen 0 accepted");
	zassert_equal(i2cm_write_read(SLAVE, d, 1, buf, 0), -EINVAL, "rlen 0 accepted");
	zassert_equal(m.writes, 0, "%d register writes on -EINVAL paths", m.writes);
}

ZTEST_SUITE(i2cm, NULL, NULL, before, NULL, NULL);
