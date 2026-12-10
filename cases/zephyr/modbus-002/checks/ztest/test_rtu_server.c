/* Hidden behaviour tests for modbus-002 (not shown to the model).
 *
 * Standards named by the prompt:
 *   [AP] Modbus Application Protocol V1.1b3: 4.2 big-endian data, 6.1/6.3/6.4/
 *        6.5/6.6/6.12 request+response layouts and state diagrams (quantity
 *        limits 2000/125/125/123, byte count == 2 x quantity, coil packing LSB
 *        first with zero padding, 05/06 echo the request, 0x10 echoes address +
 *        quantity), 7 exception responses (fc | 0x80, codes 01/02/03), order
 *        of checks: function code -> 03 (quantity/value) -> 02 (address).
 *   [SL] Modbus over Serial Line V1.02: 2.1/2.2 broadcast = address 0, writes
 *        only, never answered; 2.5.1 RTU frame <= 256 bytes, CRC low byte first;
 *        frames with a CRC error or for another address are discarded.
 */
#include <zephyr/ztest.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

extern uint16_t holding_regs[16];
extern uint16_t input_regs[8];
extern bool coils[20];
extern int mb_server_handle(const uint8_t *req, size_t req_len, uint8_t *rsp, size_t rsp_size);

#define SRV 0x11

static uint8_t reqbuf[300];
static uint8_t rsp[300];
static uint16_t holding_before[16];
static bool coils_before[20];

static uint16_t model_crc(const uint8_t *d, size_t n)
{
	uint16_t c = 0xFFFF;

	for (size_t i = 0; i < n; i++) {
		c ^= d[i];
		for (int b = 0; b < 8; b++) {
			c = (c & 1) ? (uint16_t)((c >> 1) ^ 0xA001) : (uint16_t)(c >> 1);
		}
	}
	return c;
}

/* Sends addr + PDU with a correct CRC; returns the handler's result. */
static int send(const uint8_t *frame_no_crc, size_t n)
{
	uint16_t c;

	memcpy(reqbuf, frame_no_crc, n);
	c = model_crc(reqbuf, n);
	reqbuf[n] = (uint8_t)(c & 0xFF);
	reqbuf[n + 1] = (uint8_t)(c >> 8);
	memset(rsp, 0xEE, sizeof(rsp));
	return mb_server_handle(reqbuf, n + 2, rsp, 256);
}

#define SEND(...)                                                                                  \
	({                                                                                         \
		static const uint8_t f_[] = {__VA_ARGS__};                                         \
		send(f_, sizeof(f_));                                                              \
	})

/* The response must be exactly want (addr + PDU) followed by its CRC, low
 * byte first.
 */
static void expect_rsp(int got, const uint8_t *want, size_t n, const char *what)
{
	uint16_t c = model_crc(want, n);

	zassert_equal(got, (int)(n + 2), "%s: response length %d, want %u", what, got,
		      (unsigned)(n + 2));
	zassert_mem_equal(rsp, want, n, "%s: response bytes differ", what);
	zassert_equal(rsp[n], (uint8_t)(c & 0xFF), "%s: CRC low byte", what);
	zassert_equal(rsp[n + 1], (uint8_t)(c >> 8), "%s: CRC high byte", what);
}

#define EXPECT_RSP(got, what, ...)                                                                 \
	do {                                                                                       \
		static const uint8_t w_[] = {__VA_ARGS__};                                         \
		expect_rsp((got), w_, sizeof(w_), (what));                                         \
	} while (0)

/* [AP] 7: exception response = address, fc | 0x80, exception code, CRC */
static void expect_exc(int got, uint8_t fc, uint8_t code, const char *what)
{
	uint8_t w[3] = {SRV, (uint8_t)(fc | 0x80), code};

	if (got == 5 && rsp[1] == w[1] && rsp[2] != code) {
		zassert_unreachable("%s: exception %02x, want %02x", what, rsp[2], code);
	}
	expect_rsp(got, w, 3, what);
}

static void snapshot(void)
{
	memcpy(holding_before, holding_regs, sizeof(holding_before));
	memcpy(coils_before, coils, sizeof(coils_before));
}

static void expect_unchanged(const char *what)
{
	zassert_mem_equal(holding_regs, holding_before, sizeof(holding_before),
			  "%s: holding registers changed", what);
	zassert_mem_equal(coils, coils_before, sizeof(coils_before), "%s: coils changed", what);
}

static void before(void *f)
{
	ARG_UNUSED(f);
	for (int i = 0; i < 16; i++) {
		holding_regs[i] = (uint16_t)(0x1000 + i * 0x0101);
	}
	for (int i = 0; i < 8; i++) {
		input_regs[i] = (uint16_t)(0xA000 + i * 0x0111);
	}
	/* coils 0..19: 1 0 1 1 0 0 1 0 | 1 1 1 0 0 0 0 1 | 0 1 0 1 */
	static const bool pattern[20] = {1, 0, 1, 1, 0, 0, 1, 0, 1, 1,
					 1, 0, 0, 0, 0, 1, 0, 1, 0, 1};
	memcpy(coils, pattern, sizeof(coils));
	snapshot();
}

/* Req 5 + [AP] 6.3: FC 03 response = addr, 03, byte count, big-endian values */
ZTEST(modbus_002, test_01_read_holding)
{
	int n = SEND(SRV, 0x03, 0x00, 0x01, 0x00, 0x03);

	EXPECT_RSP(n, "FC03 read 1..3", SRV, 0x03, 0x06, 0x11, 0x01, 0x12, 0x02, 0x13, 0x03);

	/* the handler reads the live globals */
	holding_regs[15] = 0xBEEF;
	n = SEND(SRV, 0x03, 0x00, 0x0F, 0x00, 0x01);
	EXPECT_RSP(n, "FC03 read 15", SRV, 0x03, 0x02, 0xBE, 0xEF);
}

/* Req 5 + [AP] 6.4: FC 04 reads input registers, separate address space */
ZTEST(modbus_002, test_02_read_input)
{
	int n = SEND(SRV, 0x04, 0x00, 0x05, 0x00, 0x03);

	EXPECT_RSP(n, "FC04 read 5..7", SRV, 0x04, 0x06, 0xA5, 0x55, 0xA6, 0x66, 0xA7, 0x77);

	/* input registers end at 7 even though holding registers go on */
	n = SEND(SRV, 0x04, 0x00, 0x06, 0x00, 0x03);
	expect_exc(n, 0x04, 0x02, "FC04 read 6..8");
	n = SEND(SRV, 0x04, 0x00, 0x08, 0x00, 0x01);
	expect_exc(n, 0x04, 0x02, "FC04 read 8");
}

/* Req 3 + [AP] 6.3 state diagram: quantity 1..125 -> else 03; then
 * start + quantity inside the map -> else 02
 */
ZTEST(modbus_002, test_03_read_holding_limits)
{
	int n;

	n = SEND(SRV, 0x03, 0x00, 0x00, 0x00, 0x10);
	zassert_equal(n, 5 + 32, "FC03 read all 16: length %d", n);
	zassert_equal(rsp[2], 32, "FC03 read all 16: byte count %u", rsp[2]);

	n = SEND(SRV, 0x03, 0x00, 0x0F, 0x00, 0x02);
	expect_exc(n, 0x03, 0x02, "FC03 read 15..16");
	n = SEND(SRV, 0x03, 0x00, 0x10, 0x00, 0x01);
	expect_exc(n, 0x03, 0x02, "FC03 read 16");
	n = SEND(SRV, 0x03, 0xFF, 0xFF, 0x00, 0x02);
	expect_exc(n, 0x03, 0x02, "FC03 read 0xFFFF qty 2 (wraps in 16 bits)");
	n = SEND(SRV, 0x03, 0x00, 0x00, 0x00, 0x7D);
	expect_exc(n, 0x03, 0x02, "FC03 qty 125 (legal quantity, beyond the map)");

	n = SEND(SRV, 0x03, 0x00, 0x00, 0x00, 0x00);
	expect_exc(n, 0x03, 0x03, "FC03 qty 0");
	n = SEND(SRV, 0x03, 0x00, 0x00, 0x00, 0x7E);
	expect_exc(n, 0x03, 0x03, "FC03 qty 126");
	/* bad quantity AND bad address: quantity is checked first */
	n = SEND(SRV, 0x03, 0x01, 0x00, 0x00, 0x7E);
	expect_exc(n, 0x03, 0x03, "FC03 addr 256 qty 126");
	n = SEND(SRV, 0x04, 0x01, 0x00, 0x00, 0x00);
	expect_exc(n, 0x04, 0x03, "FC04 addr 256 qty 0");
}

/* Req 5 + [AP] 6.1: coil status packed LSB-first from the first coil, last
 * byte zero-padded, byte count = ceil(N/8)
 */
ZTEST(modbus_002, test_04_read_coils)
{
	int n;

	/* coils 3..12 = 1 0 0 1 0 1 1 1 | 0 0 */
	n = SEND(SRV, 0x01, 0x00, 0x03, 0x00, 0x0A);
	EXPECT_RSP(n, "FC01 read 3..12", SRV, 0x01, 0x02, 0xE9, 0x00);

	/* all 20: 0x4D, 0x87, 0x0A */
	n = SEND(SRV, 0x01, 0x00, 0x00, 0x00, 0x14);
	EXPECT_RSP(n, "FC01 read 0..19", SRV, 0x01, 0x03, 0x4D, 0x87, 0x0A);

	n = SEND(SRV, 0x01, 0x00, 0x13, 0x00, 0x01);
	EXPECT_RSP(n, "FC01 read 19", SRV, 0x01, 0x01, 0x01);
}

/* Req 3 + [AP] 6.1 state diagram: quantity 1..2000 -> else 03; address -> 02 */
ZTEST(modbus_002, test_05_read_coils_limits)
{
	int n;

	n = SEND(SRV, 0x01, 0x00, 0x13, 0x00, 0x02);
	expect_exc(n, 0x01, 0x02, "FC01 read 19..20");
	n = SEND(SRV, 0x01, 0x00, 0x00, 0x07, 0xD0);
	expect_exc(n, 0x01, 0x02, "FC01 qty 2000 (legal quantity, beyond the map)");
	n = SEND(SRV, 0x01, 0x00, 0x00, 0x07, 0xD1);
	expect_exc(n, 0x01, 0x03, "FC01 qty 2001");
	n = SEND(SRV, 0x01, 0x00, 0x00, 0x00, 0x00);
	expect_exc(n, 0x01, 0x03, "FC01 qty 0");
}

/* Req 5 + [AP] 6.5: 0xFF00 = ON, 0x0000 = OFF, response echoes the request;
 * any other value -> 03; address -> 02; exceptions change nothing (req 3)
 */
ZTEST(modbus_002, test_06_write_single_coil)
{
	int n;

	n = SEND(SRV, 0x05, 0x00, 0x01, 0xFF, 0x00);
	EXPECT_RSP(n, "FC05 coil 1 ON", SRV, 0x05, 0x00, 0x01, 0xFF, 0x00);
	zassert_true(coils[1], "coil 1 not set");
	n = SEND(SRV, 0x05, 0x00, 0x00, 0x00, 0x00);
	EXPECT_RSP(n, "FC05 coil 0 OFF", SRV, 0x05, 0x00, 0x00, 0x00, 0x00);
	zassert_false(coils[0], "coil 0 not cleared");

	snapshot();
	n = SEND(SRV, 0x05, 0x00, 0x04, 0x12, 0x34);
	expect_exc(n, 0x05, 0x03, "FC05 value 0x1234");
	n = SEND(SRV, 0x05, 0x00, 0x04, 0x00, 0xFF);
	expect_exc(n, 0x05, 0x03, "FC05 value 0x00FF");
	n = SEND(SRV, 0x05, 0x00, 0x04, 0x00, 0x01);
	expect_exc(n, 0x05, 0x03, "FC05 value 0x0001");
	n = SEND(SRV, 0x05, 0x00, 0x14, 0xFF, 0x00);
	expect_exc(n, 0x05, 0x02, "FC05 coil 20");
	n = SEND(SRV, 0x05, 0x00, 0x14, 0x12, 0x34);
	expect_exc(n, 0x05, 0x03, "FC05 coil 20 value 0x1234 (value checked first)");
	expect_unchanged("FC05 exceptions");
}

/* Req 5 + [AP] 6.6: response echoes the request; address -> 02 */
ZTEST(modbus_002, test_07_write_single_register)
{
	int n;

	n = SEND(SRV, 0x06, 0x00, 0x07, 0xBE, 0xEF);
	EXPECT_RSP(n, "FC06 reg 7", SRV, 0x06, 0x00, 0x07, 0xBE, 0xEF);
	zassert_equal(holding_regs[7], 0xBEEF, "register 7 = 0x%04x", holding_regs[7]);

	n = SEND(SRV, 0x06, 0x00, 0x0F, 0x00, 0x00);
	EXPECT_RSP(n, "FC06 reg 15", SRV, 0x06, 0x00, 0x0F, 0x00, 0x00);
	zassert_equal(holding_regs[15], 0, "register 15 = 0x%04x", holding_regs[15]);

	snapshot();
	n = SEND(SRV, 0x06, 0x00, 0x10, 0x12, 0x34);
	expect_exc(n, 0x06, 0x02, "FC06 reg 16");
	expect_unchanged("FC06 reg 16");
}

/* Req 5 + [AP] 6.12: response = addr, 0x10, start, quantity */
ZTEST(modbus_002, test_08_write_multiple)
{
	int n = SEND(SRV, 0x10, 0x00, 0x02, 0x00, 0x03, 0x06, 0xAA, 0x01, 0xBB, 0x02, 0xCC,
		     0x03);

	EXPECT_RSP(n, "FC16 regs 2..4", SRV, 0x10, 0x00, 0x02, 0x00, 0x03);
	zassert_equal(holding_regs[2], 0xAA01, "reg 2 = 0x%04x", holding_regs[2]);
	zassert_equal(holding_regs[3], 0xBB02, "reg 3 = 0x%04x", holding_regs[3]);
	zassert_equal(holding_regs[4], 0xCC03, "reg 4 = 0x%04x", holding_regs[4]);
	zassert_equal(holding_regs[1], holding_before[1], "reg 1 changed");
	zassert_equal(holding_regs[5], holding_before[5], "reg 5 changed");

	n = SEND(SRV, 0x10, 0x00, 0x0E, 0x00, 0x02, 0x04, 0x00, 0x0E, 0x00, 0x0F);
	EXPECT_RSP(n, "FC16 regs 14..15", SRV, 0x10, 0x00, 0x0E, 0x00, 0x02);
	zassert_equal(holding_regs[15], 0x000F, "reg 15 = 0x%04x", holding_regs[15]);
}

/* Req 3 + [AP] 6.12 state diagram: 1 <= qty <= 123 and byte count == 2 x qty
 * -> else 03; then address -> 02; nothing written on any exception
 */
ZTEST(modbus_002, test_09_write_multiple_errors)
{
	static uint8_t f[300];
	int n;

	/* runs past register 15: no partial write */
	n = SEND(SRV, 0x10, 0x00, 0x0E, 0x00, 0x03, 0x06, 0, 1, 0, 2, 0, 3);
	expect_exc(n, 0x10, 0x02, "FC16 regs 14..16");
	expect_unchanged("FC16 regs 14..16");

	/* byte count 6 for quantity 2 */
	n = SEND(SRV, 0x10, 0x00, 0x00, 0x00, 0x02, 0x06, 0, 1, 0, 2, 0, 3);
	expect_exc(n, 0x10, 0x03, "FC16 qty 2 byte count 6");
	/* quantity 0 */
	n = SEND(SRV, 0x10, 0x00, 0x00, 0x00, 0x00, 0x00);
	expect_exc(n, 0x10, 0x03, "FC16 qty 0");
	/* bad byte count AND bad address: byte count is checked first */
	n = SEND(SRV, 0x10, 0x00, 0x20, 0x00, 0x01, 0x04, 0, 1, 0, 2);
	expect_exc(n, 0x10, 0x03, "FC16 addr 32 qty 1 byte count 4");
	expect_unchanged("FC16 03 exceptions");

	/* quantity 123 is legal (-> 02 for this map); 124 cannot fit an RTU frame */
	f[0] = SRV;
	f[1] = 0x10;
	f[2] = 0x00;
	f[3] = 0x00;
	f[4] = 0x00;
	f[5] = 123;
	f[6] = 246;
	memset(&f[7], 0x55, 246);
	n = send(f, 7 + 246);
	expect_exc(n, 0x10, 0x02, "FC16 qty 123 (legal quantity, beyond the map)");
	expect_unchanged("FC16 qty 123");
}

/* Req 3: PDU length not matching the function code's layout, or byte count
 * not matching the data present -> 03 before any other check
 */
ZTEST(modbus_002, test_10_wrong_pdu_length)
{
	int n;

	n = SEND(SRV, 0x03, 0x00, 0x00, 0x00);
	expect_exc(n, 0x03, 0x03, "FC03 missing a byte");
	n = SEND(SRV, 0x03, 0x00, 0x00, 0x00, 0x01, 0x00);
	expect_exc(n, 0x03, 0x03, "FC03 one extra byte");
	n = SEND(SRV, 0x01, 0x00, 0x00, 0x00, 0x01, 0x00);
	expect_exc(n, 0x01, 0x03, "FC01 one extra byte");
	n = SEND(SRV, 0x04, 0x00);
	expect_exc(n, 0x04, 0x03, "FC04 truncated");
	n = SEND(SRV, 0x05, 0x00, 0x01, 0xFF);
	expect_exc(n, 0x05, 0x03, "FC05 truncated");
	n = SEND(SRV, 0x06, 0x00, 0x01, 0x00, 0x05, 0x00);
	expect_exc(n, 0x06, 0x03, "FC06 one extra byte");
	n = SEND(SRV, 0x06, 0x00, 0x40, 0x00);
	expect_exc(n, 0x06, 0x03, "FC06 truncated, bad address");
	/* byte count 4 but 6 data bytes present */
	n = SEND(SRV, 0x10, 0x00, 0x00, 0x00, 0x02, 0x04, 0, 1, 0, 2, 0, 3);
	expect_exc(n, 0x10, 0x03, "FC16 byte count 4 with 6 data bytes");
	/* byte count 4 but 2 data bytes present */
	n = SEND(SRV, 0x10, 0x00, 0x00, 0x00, 0x02, 0x04, 0, 1);
	expect_exc(n, 0x10, 0x03, "FC16 byte count 4 with 2 data bytes");
	n = SEND(SRV, 0x10, 0x00, 0x00, 0x00);
	expect_exc(n, 0x10, 0x03, "FC16 truncated header");
	expect_unchanged("malformed requests");
}

/* Req 1 + [AP] 7: unsupported function code -> 01, fc | 0x80 */
ZTEST(modbus_002, test_11_unsupported_function)
{
	int n;

	n = SEND(SRV, 0x02, 0x00, 0x00, 0x00, 0x01);
	expect_exc(n, 0x02, 0x01, "FC02");
	n = SEND(SRV, 0x0F, 0x00, 0x00, 0x00, 0x01, 0x01, 0x01);
	expect_exc(n, 0x0F, 0x01, "FC15");
	n = SEND(SRV, 0x07);
	expect_exc(n, 0x07, 0x01, "FC07 (no data)");
	n = SEND(SRV, 0x2B, 0x0E, 0x01, 0x00, 0x11, 0x22, 0x33);
	expect_exc(n, 0x2B, 0x01, "FC2B");
	expect_unchanged("unsupported functions");
}

/* Req 2: bad CRC, other server, too short/too long -> no reply, no effect */
ZTEST(modbus_002, test_12_dropped_frames)
{
	static uint8_t f[300];
	int n;

	/* bad CRC on a write */
	memcpy(f, (const uint8_t[]){SRV, 0x06, 0x00, 0x01, 0x12, 0x34, 0x00, 0x00}, 8);
	n = mb_server_handle(f, 8, rsp, 256);
	zassert_equal(n, 0, "frame with a bad CRC answered (%d)", n);
	/* CRC high byte first */
	{
		uint16_t c = model_crc(f, 6);

		f[6] = (uint8_t)(c >> 8);
		f[7] = (uint8_t)(c & 0xFF);
		if (f[6] != f[7]) {
			n = mb_server_handle(f, 8, rsp, 256);
			zassert_equal(n, 0, "frame with CRC high byte first answered (%d)", n);
		}
	}
	/* other servers */
	n = SEND(0x12, 0x06, 0x00, 0x01, 0x12, 0x34);
	zassert_equal(n, 0, "frame for server 0x12 answered (%d)", n);
	n = SEND(0xF8, 0x06, 0x00, 0x01, 0x12, 0x34);
	zassert_equal(n, 0, "frame for reserved address 248 answered (%d)", n);
	n = SEND(0x12, 0x99);
	zassert_equal(n, 0, "unsupported FC for server 0x12 answered (%d)", n);
	/* too short */
	n = mb_server_handle(f, 3, rsp, 256);
	zassert_equal(n, 0, "3-byte frame answered (%d)", n);
	n = SEND(SRV);
	zassert_equal(n, 0, "3-byte frame with valid CRC answered (%d)", n);
	/* too long: 257 bytes, valid CRC, write multiple 125 regs */
	f[0] = SRV;
	f[1] = 0x10;
	f[2] = 0;
	f[3] = 0;
	f[4] = 0;
	f[5] = 1;
	f[6] = 248;
	memset(&f[7], 0, 248);
	n = send(f, 255);
	zassert_equal(n, 0, "257-byte frame answered (%d)", n);
	expect_unchanged("dropped frames");
}

/* Req 4 + [SL] 2.1: broadcast writes executed, never answered */
ZTEST(modbus_002, test_13_broadcast_writes)
{
	int n;

	n = SEND(0x00, 0x06, 0x00, 0x03, 0x43, 0x21);
	zassert_equal(n, 0, "broadcast FC06 answered (%d)", n);
	zassert_equal(holding_regs[3], 0x4321, "broadcast FC06 not executed");

	n = SEND(0x00, 0x10, 0x00, 0x08, 0x00, 0x02, 0x04, 0x11, 0x11, 0x22, 0x22);
	zassert_equal(n, 0, "broadcast FC16 answered (%d)", n);
	zassert_equal(holding_regs[8], 0x1111, "broadcast FC16 not executed (reg 8)");
	zassert_equal(holding_regs[9], 0x2222, "broadcast FC16 not executed (reg 9)");

	n = SEND(0x00, 0x05, 0x00, 0x01, 0xFF, 0x00);
	zassert_equal(n, 0, "broadcast FC05 answered (%d)", n);
	zassert_true(coils[1], "broadcast FC05 not executed");
}

/* Req 4: broadcast reads and failing broadcast requests: no reply, no effect */
ZTEST(modbus_002, test_14_broadcast_never_answered)
{
	int n;

	n = SEND(0x00, 0x03, 0x00, 0x00, 0x00, 0x01);
	zassert_equal(n, 0, "broadcast FC03 answered (%d)", n);
	n = SEND(0x00, 0x01, 0x00, 0x00, 0x00, 0x01);
	zassert_equal(n, 0, "broadcast FC01 answered (%d)", n);
	n = SEND(0x00, 0x06, 0x00, 0x20, 0x12, 0x34);
	zassert_equal(n, 0, "broadcast FC06 to address 32 answered (%d)", n);
	n = SEND(0x00, 0x05, 0x00, 0x02, 0x12, 0x34);
	zassert_equal(n, 0, "broadcast FC05 bad value answered (%d)", n);
	n = SEND(0x00, 0x10, 0x00, 0x0F, 0x00, 0x02, 0x04, 0, 1, 0, 2);
	zassert_equal(n, 0, "broadcast FC16 past the map answered (%d)", n);
	n = SEND(0x00, 0x42, 0x00);
	zassert_equal(n, 0, "broadcast unsupported FC answered (%d)", n);
	expect_unchanged("failing broadcasts");
}

ZTEST_SUITE(modbus_002, NULL, NULL, before, NULL, NULL);
