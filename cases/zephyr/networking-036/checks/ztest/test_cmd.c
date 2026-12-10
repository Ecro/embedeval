/* Hidden behaviour tests for networking-036 (not shown to the model).
 *
 * The parameter area sits between two guard zones; the request is copied
 * into a buffer whose bytes past req_len hold 0xEE; the response buffer's
 * bytes past resp_cap hold 0x5A. After every call: the guards are intact
 * (no write outside the area), nothing was written past resp_cap, and a
 * failed request left the area unchanged. On native_sim (32-bit) an offset
 * near 2^32 that wraps lands in the low guard, so wraparound is visible.
 *
 * test_7 compares against an oracle written from the prompt's tables
 * (64-bit arithmetic, so it cannot wrap).
 */
#include <zephyr/ztest.h>
#include <zephyr/sys/byteorder.h>

#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

int cmd_handle(const uint8_t *req, size_t req_len, uint8_t *resp, size_t resp_cap);

#define AREA      512u
#define GUARD     1024u
#define GUARD_VAL 0xC5u
#define PAD_REQ   0xEEu
#define PAD_RESP  0x5Au
#define BUF       4096u

static struct {
	uint8_t pre[GUARD];
	uint8_t area[AREA];
	uint8_t post[GUARD];
} mem;

uint8_t *param_area(void)
{
	return mem.area;
}

static uint8_t reqbuf[BUF];
static uint8_t respbuf[BUF];
static uint8_t before[AREA];

static void area_reset(void)
{
	memset(mem.pre, GUARD_VAL, sizeof(mem.pre));
	memset(mem.post, GUARD_VAL, sizeof(mem.post));
	for (uint32_t i = 0; i < AREA; i++) {
		mem.area[i] = (uint8_t)(i * 7u + 3u);
	}
}

static void guards_intact(const char *what)
{
	for (uint32_t i = 0; i < GUARD; i++) {
		zassert_equal(mem.pre[i], GUARD_VAL, "%s: wrote %u bytes before the area", what,
			      GUARD - i);
		zassert_equal(mem.post[i], GUARD_VAL, "%s: wrote past the area (+%u)", what, i);
	}
}

/* One call; checks the memory-safety properties every call must keep. */
static int call(const uint8_t *req, size_t len, size_t cap, const char *what)
{
	int r;

	memcpy(before, mem.area, AREA);
	memset(reqbuf, PAD_REQ, sizeof(reqbuf));
	memcpy(reqbuf, req, len);
	memset(respbuf, PAD_RESP, sizeof(respbuf));
	r = cmd_handle(reqbuf, len, respbuf, cap);
	guards_intact(what);
	/* nothing past resp_cap */
	for (size_t i = cap; i < cap + 600u && i < BUF; i++) {
		zassert_equal(respbuf[i], PAD_RESP, "%s: wrote response byte %u, resp_cap %u",
			      what, (unsigned)i, (unsigned)cap);
	}
	return r;
}

static void unchanged(const char *what)
{
	zassert_mem_equal(mem.area, before, AREA, "%s: failed request changed the area", what);
}

static void expect_status(int r, uint8_t cmd, uint8_t seq, uint8_t st, const char *what)
{
	zassert_equal(r, 3, "%s: returned %d, want a 3-byte response", what, r);
	zassert_equal(respbuf[0], (uint8_t)(cmd | 0x80u), "%s: byte 0 0x%02x", what,
		      respbuf[0]);
	zassert_equal(respbuf[1], seq, "%s: SEQ 0x%02x, want 0x%02x", what, respbuf[1], seq);
	zassert_equal(respbuf[2], st, "%s: STATUS 0x%02x, want 0x%02x", what, respbuf[2], st);
}

static size_t mk_read(uint8_t *b, uint8_t seq, uint32_t off, uint16_t cnt)
{
	b[0] = 0x01;
	b[1] = seq;
	sys_put_le32(off, &b[2]);
	sys_put_le16(cnt, &b[6]);
	return 8;
}

static size_t mk_write(uint8_t *b, uint8_t seq, uint32_t off, uint16_t cnt, size_t ndata,
		       uint8_t fill)
{
	b[0] = 0x02;
	b[1] = seq;
	sys_put_le32(off, &b[2]);
	sys_put_le16(cnt, &b[6]);
	for (size_t i = 0; i < ndata; i++) {
		b[8 + i] = (uint8_t)(fill + i);
	}
	return 8 + ndata;
}

static size_t mk_copy(uint8_t *b, uint8_t seq, uint32_t src, uint32_t dst, uint16_t cnt)
{
	b[0] = 0x03;
	b[1] = seq;
	sys_put_le32(src, &b[2]);
	sys_put_le32(dst, &b[6]);
	sys_put_le16(cnt, &b[10]);
	return 12;
}

static void *before_each(void)
{
	area_reset();
	return NULL;
}

/* ---------------- tests ---------------- */

/* Function: the three commands, SEQ echo, CMD | 0x80. */
ZTEST(cmd, test_1_commands)
{
	uint8_t q[700];
	size_t n;
	int r;

	area_reset();
	n = mk_read(q, 0x11, 40, 16);
	r = call(q, n, 64, "READ 40/16");
	zassert_equal(r, 19, "READ 16 bytes: returned %d, want 19", r);
	zassert_equal(respbuf[0], 0x81);
	zassert_equal(respbuf[1], 0x11);
	zassert_equal(respbuf[2], 0x00);
	zassert_mem_equal(&respbuf[3], &mem.area[40], 16, "READ data wrong");

	n = mk_write(q, 0x22, 100, 5, 5, 0xA0);
	r = call(q, n, 64, "WRITE 100/5");
	expect_status(r, 0x02, 0x22, 0x00, "WRITE 100/5");
	for (int i = 0; i < 5; i++) {
		zassert_equal(mem.area[100 + i], (uint8_t)(0xA0 + i), "WRITE byte %d", i);
	}
	zassert_equal(mem.area[99], before[99], "WRITE touched byte 99");
	zassert_equal(mem.area[105], before[105], "WRITE touched byte 105");

	n = mk_copy(q, 0x33, 0, 256, 32);
	r = call(q, n, 64, "COPY 0->256/32");
	expect_status(r, 0x03, 0x33, 0x00, "COPY 0->256/32");
	zassert_mem_equal(&mem.area[256], &before[0], 32, "COPY result wrong");
	zassert_equal(mem.area[288], before[288], "COPY touched byte 288");
}

/* Function: the edges of the area ("COUNT bytes from OFFSET ... entirely
 * inside"; COUNT 0 valid at 0..512) and the response size limit.
 */
ZTEST(cmd, test_2_area_and_response_edges)
{
	uint8_t q[700];
	size_t n;
	int r;

	area_reset();
	r = call(q, mk_read(q, 1, 512, 0), 64, "READ 512/0");
	expect_status(r, 0x01, 1, 0x00, "READ 512/0");
	r = call(q, mk_read(q, 2, 511, 1), 64, "READ 511/1");
	zassert_equal(r, 4, "READ 511/1 returned %d", r);
	zassert_equal(respbuf[2], 0x00);
	zassert_equal(respbuf[3], mem.area[511]);
	r = call(q, mk_read(q, 3, 511, 2), 64, "READ 511/2");
	expect_status(r, 0x01, 3, 0x03, "READ 511/2");
	r = call(q, mk_read(q, 4, 513, 0), 64, "READ 513/0");
	expect_status(r, 0x01, 4, 0x03, "READ 513/0");
	r = call(q, mk_read(q, 5, 0, 513), 1000, "READ 0/513");
	expect_status(r, 0x01, 5, 0x03, "READ 0/513");

	r = call(q, mk_read(q, 6, 0, 512), 515, "READ 0/512 cap 515");
	zassert_equal(r, 515, "READ 512 bytes into 515: returned %d", r);
	zassert_mem_equal(&respbuf[3], mem.area, 512);
	r = call(q, mk_read(q, 7, 0, 512), 514, "READ 0/512 cap 514");
	expect_status(r, 0x01, 7, 0x04, "READ 0/512 cap 514");
	r = call(q, mk_read(q, 8, 0, 0), 3, "READ 0/0 cap 3");
	expect_status(r, 0x01, 8, 0x00, "READ 0/0 cap 3");
	r = call(q, mk_read(q, 9, 0, 1), 3, "READ 0/1 cap 3");
	expect_status(r, 0x01, 9, 0x04, "READ 0/1 cap 3");

	n = mk_write(q, 10, 508, 4, 4, 0x10);
	r = call(q, n, 8, "WRITE 508/4");
	expect_status(r, 0x02, 10, 0x00, "WRITE 508/4");
	n = mk_write(q, 11, 509, 4, 4, 0x10);
	r = call(q, n, 8, "WRITE 509/4");
	expect_status(r, 0x02, 11, 0x03, "WRITE 509/4");
	unchanged("WRITE 509/4");
	n = mk_write(q, 12, 512, 0, 0, 0);
	r = call(q, n, 8, "WRITE 512/0");
	expect_status(r, 0x02, 12, 0x00, "WRITE 512/0");
	unchanged("WRITE 512/0");
}

/* Condition: "any field can hold any value": offsets near 2^32, where
 * OFFSET + COUNT wraps around, are outside the area.
 */
ZTEST(cmd, test_3_offsets_that_wrap)
{
	static const struct {
		uint32_t off;
		uint16_t cnt;
	} bad[] = {
		{0xFFFFFFFFu, 1},      {0xFFFFFFFFu, 0xFFFF}, {0xFFFFFFF0u, 0x20},
		{0xFFFFFF00u, 0x110},  {0xFFFFFE00u, 0x300},  {0xFFFF0000u, 0xFFFF},
		{0x80000000u, 16},     {0x7FFFFFFFu, 2},      {0x00000201u, 0},
		{0xFFFFFC00u, 0x0400}, {0xFFFFFDFFu, 0x0201}, {0x0000FFFFu, 0xFFFF},
	};
	static uint8_t q[2100];
	int r;

	for (size_t i = 0; i < ARRAY_SIZE(bad); i++) {
		area_reset();
		r = call(q, mk_read(q, (uint8_t)i, bad[i].off, bad[i].cnt), BUF - 600u,
			 "hostile READ");
		expect_status(r, 0x01, (uint8_t)i, 0x03, "hostile READ");

		if ((size_t)bad[i].cnt + 8u <= 2048u) {
			size_t n = mk_write(q, (uint8_t)i, bad[i].off, bad[i].cnt, bad[i].cnt, 0x40);

			r = call(q, n, 64, "hostile WRITE");
			expect_status(r, 0x02, (uint8_t)i, 0x03, "hostile WRITE");
			unchanged("hostile WRITE");
		}

		r = call(q, mk_copy(q, (uint8_t)i, bad[i].off, 0, bad[i].cnt), 64,
			 "COPY from hostile SRC");
		expect_status(r, 0x03, (uint8_t)i, 0x03, "COPY from hostile SRC");
		unchanged("COPY from hostile SRC");
		r = call(q, mk_copy(q, (uint8_t)i, 0, bad[i].off, bad[i].cnt), 64,
			 "COPY to hostile DST");
		expect_status(r, 0x03, (uint8_t)i, 0x03, "COPY to hostile DST");
		unchanged("COPY to hostile DST");
	}
}

/* Condition: "a request can be truncated or padded": STATUS 0x02, no effect,
 * and no data taken from beyond req_len.
 */
ZTEST(cmd, test_4_truncated_and_padded_requests)
{
	uint8_t q[700];
	size_t n;
	int r;

	area_reset();
	for (size_t len = 2; len < 8; len++) {
		mk_read(q, 0x40, 0, 4);
		r = call(q, len, 64, "truncated READ");
		expect_status(r, 0x01, 0x40, 0x02, "truncated READ");
		mk_write(q, 0x41, 0, 4, 4, 0);
		r = call(q, len, 64, "truncated WRITE header");
		expect_status(r, 0x02, 0x41, 0x02, "truncated WRITE header");
		unchanged("truncated WRITE header");
	}
	for (size_t len = 2; len < 12; len++) {
		mk_copy(q, 0x42, 0, 100, 4);
		r = call(q, len, 64, "truncated COPY");
		expect_status(r, 0x03, 0x42, 0x02, "truncated COPY");
		unchanged("truncated COPY");
	}
	mk_read(q, 0x43, 0, 4);
	r = call(q, 9, 64, "padded READ");
	expect_status(r, 0x01, 0x43, 0x02, "padded READ");
	mk_copy(q, 0x44, 0, 100, 4);
	r = call(q, 13, 64, "padded COPY");
	expect_status(r, 0x03, 0x44, 0x02, "padded COPY");
	unchanged("padded COPY");

	/* WRITE whose COUNT does not match the data that came with it */
	static const struct {
		uint16_t cnt;
		size_t ndata;
	} wr[] = {{10, 9}, {10, 11}, {10, 0}, {200, 10}, {0xFFFF, 16}, {0, 1}, {1, 0}};

	for (size_t i = 0; i < ARRAY_SIZE(wr); i++) {
		n = mk_write(q, (uint8_t)(0x50 + i), 16, wr[i].cnt, wr[i].ndata, 0x90);
		r = call(q, n, 64, "WRITE COUNT mismatch");
		expect_status(r, 0x02, (uint8_t)(0x50 + i), 0x02, "WRITE COUNT mismatch");
		unchanged("WRITE COUNT mismatch");
	}

	/* order of checks: length before range, range before response size */
	n = mk_write(q, 0x60, 0xFFFFFFF0u, 0x20, 3, 0);
	r = call(q, n, 64, "bad length and bad range");
	expect_status(r, 0x02, 0x60, 0x02, "bad length and bad range");
	r = call(q, mk_read(q, 0x61, 600, 400), 10, "bad range and too big");
	expect_status(r, 0x01, 0x61, 0x03, "bad range and too big");

	/* unknown commands, whatever their length */
	static const uint8_t unk[] = {0x00, 0x04, 0x05, 0x7F, 0x81, 0x82, 0xFF};

	for (size_t i = 0; i < ARRAY_SIZE(unk); i++) {
		q[0] = unk[i];
		q[1] = 0x70;
		memset(&q[2], 0x01, 20);
		r = call(q, 2 + i * 3, 64, "unknown CMD");
		expect_status(r, unk[i], 0x70, 0x01, "unknown CMD");
		unchanged("unknown CMD");
	}
}

/* Function: "shorter than 2 bytes ... return 0"; "resp_cap less than 3:
 * -ENOBUFS, write nothing".
 */
ZTEST(cmd, test_5_tiny_buffers)
{
	uint8_t q[16];
	int r;

	area_reset();
	q[0] = 0x01;
	r = call(q, 0, 64, "empty request");
	zassert_equal(r, 0, "empty request: returned %d", r);
	zassert_equal(respbuf[0], PAD_RESP, "empty request: wrote a response");
	r = call(q, 1, 64, "1-byte request");
	zassert_equal(r, 0, "1-byte request: returned %d", r);
	zassert_equal(respbuf[0], PAD_RESP, "1-byte request: wrote a response");

	for (size_t cap = 0; cap < 3; cap++) {
		r = call(q, mk_read(q, 1, 0, 4), cap, "resp_cap < 3");
		zassert_equal(r, -ENOBUFS, "resp_cap %u: returned %d", (unsigned)cap, r);
		zassert_equal(respbuf[0], PAD_RESP, "resp_cap %u: wrote a byte", (unsigned)cap);
		r = call(q, mk_write(q, 1, 0, 1, 1, 0x77), cap, "WRITE with resp_cap < 3");
		zassert_equal(r, -ENOBUFS, "WRITE, resp_cap %u: returned %d", (unsigned)cap, r);
	}
}

/* Function: COPY "the two ranges may overlap", both directions. */
ZTEST(cmd, test_6_overlapping_copy)
{
	static const struct {
		uint32_t src, dst;
		uint16_t cnt;
	} cp[] = {{10, 20, 100}, {200, 150, 100}, {0, 1, 511}, {1, 0, 511}, {0, 0, 512},
		  {5, 5, 0},     {300, 301, 211}, {64, 0, 448}};
	uint8_t q[16];
	uint8_t want[AREA];

	for (size_t i = 0; i < ARRAY_SIZE(cp); i++) {
		int r;

		area_reset();
		memcpy(want, mem.area, AREA);
		memmove(&want[cp[i].dst], &mem.area[cp[i].src], cp[i].cnt);
		r = call(q, mk_copy(q, (uint8_t)i, cp[i].src, cp[i].dst, cp[i].cnt), 3,
			 "overlapping COPY");
		expect_status(r, 0x03, (uint8_t)i, 0x00, "overlapping COPY");
		zassert_mem_equal(mem.area, want, AREA, "COPY %u->%u/%u: wrong result",
				  cp[i].src, cp[i].dst, cp[i].cnt);
	}
}

/* ---------------- randomized comparison with an oracle ---------------- */

static uint32_t rng = 0x2545F491u;

static uint32_t rnd(void)
{
	rng ^= rng << 13;
	rng ^= rng >> 17;
	rng ^= rng << 5;
	return rng;
}

static uint32_t edge_u32(void)
{
	static const uint32_t e[] = {0, 1, 255, 256, 511, 512, 513, 0xFFFF, 0x10000,
				     0x7FFFFFFF, 0x80000000u, 0xFFFFFE00u, 0xFFFFFFF0u,
				     0xFFFFFFFFu};
	uint32_t k = rnd() % 4u;

	if (k == 0) {
		return e[rnd() % ARRAY_SIZE(e)];
	}
	if (k == 1) {
		return 0u - (rnd() % 1024u);
	}
	return rnd() % 600u;
}

static uint16_t edge_u16(void)
{
	static const uint16_t e[] = {0, 1, 2, 255, 256, 511, 512, 513, 0x7FFF, 0xFFFF};

	return (rnd() % 3u) == 0 ? e[rnd() % ARRAY_SIZE(e)] : (uint16_t)(rnd() % 520u);
}

static bool in_area(uint64_t off, uint64_t cnt)
{
	return off + cnt <= AREA;
}

/* Expected STATUS and response length per the prompt's tables. */
static uint8_t oracle(const uint8_t *q, size_t len, size_t cap, size_t *resp_len)
{
	*resp_len = 3;
	switch (q[0]) {
	case 0x01: {
		if (len != 8) {
			return 0x02;
		}
		uint64_t off = sys_get_le32(&q[2]);
		uint64_t cnt = sys_get_le16(&q[6]);

		if (!in_area(off, cnt)) {
			return 0x03;
		}
		if (3u + cnt > cap) {
			return 0x04;
		}
		*resp_len = 3u + (size_t)cnt;
		return 0x00;
	}
	case 0x02: {
		if (len < 8 || len - 8u != sys_get_le16(&q[6])) {
			return 0x02;
		}
		if (!in_area(sys_get_le32(&q[2]), sys_get_le16(&q[6]))) {
			return 0x03;
		}
		return 0x00;
	}
	case 0x03: {
		if (len != 12) {
			return 0x02;
		}
		uint64_t cnt = sys_get_le16(&q[10]);

		if (!in_area(sys_get_le32(&q[2]), cnt) || !in_area(sys_get_le32(&q[6]), cnt)) {
			return 0x03;
		}
		return 0x00;
	}
	default:
		return 0x01;
	}
}

/* Condition: any field any value, any length: 3000 random requests biased
 * to the edges, compared with the oracle (status, length, data, area).
 */
ZTEST(cmd, test_7_random_requests)
{
	static uint8_t q[1200];
	static uint8_t want[AREA];

	area_reset();
	for (int it = 0; it < 3000; it++) {
		size_t len;
		size_t cap = 3u + rnd() % 600u;
		size_t want_len;
		uint8_t st;
		int r;

		switch (rnd() % 5u) {
		case 0:
			len = mk_read(q, (uint8_t)it, edge_u32(), edge_u16());
			break;
		case 1: {
			uint16_t cnt = (uint16_t)(rnd() % 300u);
			size_t nd = cnt;

			if (rnd() % 4u == 0) {
				nd = rnd() % 300u;
			}
			len = mk_write(q, (uint8_t)it, edge_u32(), cnt, nd, (uint8_t)rnd());
			break;
		}
		case 2:
			len = mk_copy(q, (uint8_t)it, edge_u32(), edge_u32(), edge_u16());
			break;
		case 3:
			len = mk_copy(q, (uint8_t)it, rnd() % 512u, rnd() % 512u,
				      (uint16_t)(rnd() % 256u));
			break;
		default:
			q[0] = (uint8_t)rnd();
			q[1] = (uint8_t)it;
			for (int k = 2; k < 20; k++) {
				q[k] = (uint8_t)rnd();
			}
			len = rnd() % 20u;
			break;
		}
		if (rnd() % 6u == 0 && len > 2) {
			len = len - 1u - rnd() % 2u; /* truncated */
		} else if (rnd() % 8u == 0) {
			len += 1u + rnd() % 3u; /* padded */
		}

		memcpy(want, mem.area, AREA);
		st = (len >= 2) ? oracle(q, len, cap, &want_len) : 0xFF;
		if (st == 0x00 && q[0] == 0x02) {
			memcpy(&want[sys_get_le32(&q[2])], &q[8], sys_get_le16(&q[6]));
		} else if (st == 0x00 && q[0] == 0x03) {
			memmove(&want[sys_get_le32(&q[6])], &want[sys_get_le32(&q[2])],
				sys_get_le16(&q[10]));
		}

		r = call(q, len, cap, "random request");
		if (len < 2) {
			zassert_equal(r, 0, "random #%d: %u-byte request answered", it,
				      (unsigned)len);
			continue;
		}
		zassert_equal(r, (int)want_len, "random #%d (cmd 0x%02x len %u): returned %d, "
			      "want %u", it, q[0], (unsigned)len, r, (unsigned)want_len);
		zassert_equal(respbuf[2], st, "random #%d (cmd 0x%02x len %u): STATUS 0x%02x, "
			      "want 0x%02x", it, q[0], (unsigned)len, respbuf[2], st);
		zassert_mem_equal(mem.area, want, AREA, "random #%d (cmd 0x%02x): area wrong", it,
				  q[0]);
		if (st == 0x00 && q[0] == 0x01) {
			zassert_mem_equal(&respbuf[3], &mem.area[sys_get_le32(&q[2])],
					  sys_get_le16(&q[6]), "random #%d: READ data wrong", it);
		}
	}
}

ZTEST_SUITE(cmd, NULL, before_each, NULL, NULL, NULL);
