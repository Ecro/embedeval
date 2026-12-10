/* Hidden behaviour tests for uart-032 (not shown to the model).
 *
 * Streams are built from frames that are sent intact (expected), damaged
 * frames (a byte flipped, lost or doubled) and noise. Every stream is
 * self-checked: the only places in it where a valid frame (sync, LEN <= 64,
 * CRC) can be read are the intact frames, so any parser that meets the
 * requirement delivers exactly the intact frames, whatever its design.
 * Each stream ends with 100 idle 0x00 bytes ("at least 100 more bytes always
 * arrive"), so a parser may deliver a frame late, but must deliver it.
 * Bytes are fed in chunks of pseudo-random size (1..40), from one thread.
 */
#include <zephyr/ztest.h>

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

void proto_init(void);
void proto_rx(const uint8_t *data, size_t len);

#define MAXP      64u
#define MAX_FR    512
#define STREAM_SZ 40000u
#define IDLE_TAIL 100u

/* ---------------- delivery recorder (the platform's proto_deliver) ------- */

struct frame {
	uint8_t type;
	uint8_t len;
	uint8_t payload[255];
};

static struct frame got[MAX_FR];
static int n_got;
static int n_bad_len; /* deliveries with len > 64 */

void proto_deliver(uint8_t type, const uint8_t *payload, size_t len)
{
	if (len > MAXP) {
		n_bad_len++;
		return;
	}
	if (n_got < MAX_FR) {
		got[n_got].type = type;
		got[n_got].len = (uint8_t)len;
		memcpy(got[n_got].payload, payload, len);
	}
	n_got++;
}

/* ---------------- stream builder ---------------- */

static uint32_t rng = 1;

static uint32_t rnd(void)
{
	rng ^= rng << 13;
	rng ^= rng >> 17;
	rng ^= rng << 5;
	return rng;
}

static uint16_t crc_ccitt_false(const uint8_t *p, size_t n)
{
	uint16_t c = 0xFFFF;

	while (n--) {
		c ^= (uint16_t)(*p++) << 8;
		for (int i = 0; i < 8; i++) {
			c = (c & 0x8000u) ? (uint16_t)((c << 1) ^ 0x1021u) : (uint16_t)(c << 1);
		}
	}
	return c;
}

static uint8_t stream[STREAM_SZ];
static size_t slen;
static struct frame expect[MAX_FR];
static size_t expect_at[MAX_FR];
static int n_expect;

static void reset_stream(uint32_t seed)
{
	rng = seed;
	slen = 0;
	n_expect = 0;
}

static void put(uint8_t b)
{
	zassert_true(slen < STREAM_SZ, "test stream overflow");
	stream[slen++] = b;
}

/* Encode a frame into out[]; returns its size. LEN may exceed 64 here. */
static size_t encode(uint8_t *out, uint8_t type, const uint8_t *payload, size_t len)
{
	uint16_t crc;

	out[0] = 0xAA;
	out[1] = 0x55;
	out[2] = (uint8_t)len;
	out[3] = type;
	memcpy(&out[4], payload, len);
	crc = crc_ccitt_false(&out[2], len + 2u);
	out[4 + len] = (uint8_t)(crc >> 8);
	out[5 + len] = (uint8_t)crc;
	return len + 6u;
}

static void random_frame(struct frame *f, int idx)
{
	f->type = (uint8_t)(0x10u + (unsigned int)idx);
	f->len = (uint8_t)(rnd() % (MAXP + 1u));
	for (int i = 0; i < f->len; i++) {
		f->payload[i] = (uint8_t)rnd();
	}
	/* sync-like bytes inside payloads (there is no byte stuffing) */
	if (f->len >= 4 && (idx % 3) == 0) {
		size_t at = rnd() % (f->len - 3u);

		f->payload[at] = 0xAA;
		f->payload[at + 1] = 0x55;
		f->payload[at + 2] = (uint8_t)(rnd() % 70u);
	}
}

static void add_intact(const struct frame *f)
{
	uint8_t tmp[300];
	size_t n = encode(tmp, f->type, f->payload, f->len);

	zassert_true(n_expect < MAX_FR);
	expect[n_expect] = *f;
	expect_at[n_expect] = slen;
	n_expect++;
	for (size_t i = 0; i < n; i++) {
		put(tmp[i]);
	}
}

enum damage { FLIP, LOSE, DOUBLE };

static void add_damaged(const struct frame *f, enum damage d, size_t pos, uint8_t mask)
{
	uint8_t tmp[300];
	size_t n = encode(tmp, f->type, f->payload, f->len);

	pos %= n;
	/* a doubled first or last byte leaves the frame itself intact */
	if (d == DOUBLE && pos == 0) {
		put(tmp[0]);
		add_intact(f);
		return;
	}
	if (d == DOUBLE && pos == n - 1u) {
		add_intact(f);
		put(tmp[n - 1u]);
		return;
	}
	for (size_t i = 0; i < n; i++) {
		if (i == pos && d == LOSE) {
			continue;
		}
		put(i == pos && d == FLIP ? (uint8_t)(tmp[i] ^ mask) : tmp[i]);
		if (i == pos && d == DOUBLE) {
			put(tmp[i]);
		}
	}
}

static void add_noise(size_t n)
{
	for (size_t i = 0; i < n; i++) {
		uint8_t b = (uint8_t)rnd();

		put(b == 0xAA ? 0xAB : b);
	}
}

/* A fake header (sync + LEN + TYPE + a few bytes) that never completes. */
static void add_fake_header(void)
{
	put(0xAA);
	put(0x55);
	put((uint8_t)(rnd() % 65u));
	put((uint8_t)rnd());
	add_noise(rnd() % 8u);
}

/* Self-check: valid frames can be parsed only at the intact frames' starts. */
static void self_check(void)
{
	int k = 0;

	for (size_t i = 0; i + 6u <= slen; i++) {
		if (stream[i] != 0xAA || stream[i + 1] != 0x55 || stream[i + 2] > MAXP) {
			continue;
		}
		size_t len = stream[i + 2];

		if (i + len + 6u > slen) {
			continue;
		}
		uint16_t c = crc_ccitt_false(&stream[i + 2], len + 2u);

		if (stream[i + 4 + len] != (uint8_t)(c >> 8) ||
		    stream[i + 5 + len] != (uint8_t)c) {
			continue;
		}
		while (k < n_expect && expect_at[k] < i) {
			k++;
		}
		zassert_true(k < n_expect && expect_at[k] == i,
			     "TEST DATA BUG: accidental valid frame at offset %u", (unsigned)i);
	}
}

/* Feed the stream (plus the idle tail) and compare the deliveries. */
static void run_and_check(const char *what)
{
	size_t i = 0;
	uint32_t chunk_rng = 0x9E3779B9u ^ (uint32_t)slen;

	for (size_t t = 0; t < IDLE_TAIL; t++) {
		put(0x00);
	}
	self_check();

	n_got = 0;
	n_bad_len = 0;
	proto_init();
	while (i < slen) {
		chunk_rng = chunk_rng * 1103515245u + 12345u;
		size_t c = 1u + (chunk_rng >> 16) % 40u;

		if (c > slen - i) {
			c = slen - i;
		}
		proto_rx(&stream[i], c);
		i += c;
	}

	/* the protocol's frames carry at most 64 payload bytes */
	zassert_equal(n_bad_len, 0, "%s: %d deliveries with len > 64", what, n_bad_len);
	/* "delivered exactly once, in order; nothing else may be delivered" */
	zassert_equal(n_got, n_expect, "%s: %d frames delivered, %d sent intact", what, n_got,
		      n_expect);
	for (int k = 0; k < n_expect; k++) {
		zassert_true(got[k].type == expect[k].type && got[k].len == expect[k].len &&
				     memcmp(got[k].payload, expect[k].payload, expect[k].len) == 0,
			     "%s: delivery %d is not intact frame %d (type 0x%02x len %u, want "
			     "type 0x%02x len %u)",
			     what, k, k, got[k].type, got[k].len, expect[k].type, expect[k].len);
	}
}

/* ---------------- tests ---------------- */

/* Function: frames back to back, split across proto_rx() calls of any size
 * ("chunks of any size"), payloads containing 0xAA 0x55 ("no byte stuffing").
 */
ZTEST(frame_parser, test_1_clean_stream)
{
	struct frame f;

	reset_stream(0x1234567u);
	for (int i = 0; i < 80; i++) {
		random_frame(&f, i);
		if (i == 5) {
			f.len = 0;
		}
		if (i == 6) {
			f.len = 64;
		}
		add_intact(&f);
	}
	run_and_check("clean stream");
}

/* Condition: "bytes ... received with wrong bits". A frame with any one byte
 * altered must not be delivered; the frames around it must.
 */
ZTEST(frame_parser, test_2_corrupted_byte)
{
	struct frame a, b, c;
	static const uint8_t masks[] = {0x01, 0x80, 0x24, 0xFF};

	reset_stream(0xC0FFEEu);
	for (int i = 0; i < 26 * 4; i++) {
		random_frame(&a, 3 * i);
		random_frame(&b, 3 * i + 1);
		b.len = 20;
		random_frame(&c, 3 * i + 2);
		add_intact(&a);
		add_damaged(&b, FLIP, (size_t)(i / 4), masks[i % 4]);
		add_intact(&c);
	}
	run_and_check("corrupted byte");
}

/* Condition: "Bytes can be lost". The next frame follows the damaged one
 * immediately, so its start lies inside the bytes the damaged frame's LEN
 * claims; it arrived intact and must be delivered.
 */
ZTEST(frame_parser, test_3_lost_byte)
{
	struct frame a, b, c;

	reset_stream(0xBADF00Du);
	for (int pos = 0; pos < 30; pos++) {
		for (int rep = 0; rep < 2; rep++) {
			int idx = 6 * pos + 3 * rep;

			random_frame(&a, idx);
			random_frame(&b, idx + 1);
			b.len = (uint8_t)(rep == 0 ? 24 : 4 + pos);
			random_frame(&c, idx + 2);
			add_intact(&a);
			add_damaged(&b, LOSE, (size_t)pos, 0);
			add_intact(&c);
		}
	}
	run_and_check("lost byte");
}

/* Condition: bytes can be "received twice". */
ZTEST(frame_parser, test_4_doubled_byte)
{
	struct frame a, b, c;

	reset_stream(0xD0B1Eu);
	for (int pos = 0; pos < 30; pos++) {
		random_frame(&a, 3 * pos);
		random_frame(&b, 3 * pos + 1);
		b.len = 24;
		random_frame(&c, 3 * pos + 2);
		add_intact(&a);
		add_damaged(&b, DOUBLE, (size_t)pos, 0);
		add_intact(&c);
	}
	run_and_check("doubled byte");
}

/* Condition: "noise bytes between frames", including sync patterns and
 * headers that never complete.
 */
ZTEST(frame_parser, test_5_noise_and_false_headers)
{
	struct frame f;

	reset_stream(0x5EED5u);
	for (int i = 0; i < 120; i++) {
		random_frame(&f, i);
		switch (i % 4) {
		case 0:
			add_noise(1 + rnd() % 30u);
			break;
		case 1:
			add_fake_header();
			break;
		case 2:
			put(0xAA);
			break;
		default:
			break;
		}
		add_intact(&f);
	}
	run_and_check("noise and false headers");
}

/* Condition: "The peer is not trusted: it may send any byte values, in any
 * lengths" + "A frame whose LEN is above 64 is not a valid frame": frames
 * with LEN 65..255 and a correct CRC are never delivered, and the parser
 * keeps working afterwards.
 */
ZTEST(frame_parser, test_6_hostile_lengths)
{
	static const uint8_t lens[] = {65, 66, 100, 128, 200, 254, 255};
	uint8_t big[300];
	uint8_t pay[255];
	struct frame f;

	reset_stream(0xE711u);
	for (size_t i = 0; i < ARRAY_SIZE(lens); i++) {
		for (size_t k = 0; k < sizeof(pay); k++) {
			pay[k] = (uint8_t)(0x5Au ^ (k * 13u));
			if (pay[k] == 0xAA) {
				pay[k] = 0xAB;
			}
		}
		size_t n = encode(big, 0x7F, pay, lens[i]);

		for (size_t k = 0; k < n; k++) {
			put(big[k]);
		}
		random_frame(&f, (int)i);
		add_intact(&f);
		/* a burst of maximal-length headers */
		for (int k = 0; k < 40; k++) {
			put(0xAA);
			put(0x55);
			put(0xFF);
			put(0xFF);
		}
		random_frame(&f, (int)i + 50);
		add_intact(&f);
	}
	run_and_check("hostile lengths");
}

/* All conditions at once: a long run over a link that flips, loses and
 * doubles bytes and adds noise.
 */
ZTEST(frame_parser, test_7_random_link)
{
	struct frame f;

	reset_stream(0xA5A5A5u);
	for (int i = 0; i < 400; i++) {
		uint32_t r = rnd() % 10u;

		random_frame(&f, i);
		switch (r) {
		case 0:
			add_damaged(&f, FLIP, rnd(), (uint8_t)(1u << (rnd() % 8u)));
			break;
		case 1:
			add_damaged(&f, LOSE, rnd(), 0);
			break;
		case 2:
			add_damaged(&f, DOUBLE, rnd(), 0);
			break;
		case 3:
			add_noise(rnd() % 20u);
			add_intact(&f);
			break;
		case 4:
			add_fake_header();
			add_intact(&f);
			break;
		default:
			add_intact(&f);
			break;
		}
	}
	run_and_check("random link");
}

ZTEST_SUITE(frame_parser, NULL, NULL, NULL, NULL, NULL);
