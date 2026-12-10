/* Hidden behaviour tests for modbus-001 (not shown to the model).
 *
 * Standards named by the prompt:
 *   [SL]  Modbus over Serial Line V1.02: 2.5.1 RTU frame (address, PDU, CRC;
 *         max 256 bytes), 2.5.1.2 + 6.2.2 CRC-16 (preset 0xFFFF, polynomial
 *         0xA001 reflected, low-order byte sent first), 2.2 addressing
 *         (0 broadcast, 1..247 individual, 248..255 reserved).
 *   [AP]  Modbus Application Protocol V1.1b3: 4.1 PDU (function code alone is
 *         a valid PDU, max 253 bytes).
 */
#include <zephyr/ztest.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>

#define MB_FRAME_UNICAST    0
#define MB_FRAME_BROADCAST  1
#define MB_ERR_LENGTH      (-1)
#define MB_ERR_CRC         (-2)
#define MB_ERR_NOT_FOR_US  (-3)
#define MB_ERR_ADDR        (-4)

extern uint16_t mb_crc16(const uint8_t *data, size_t len);
extern int mb_rtu_check_frame(const uint8_t *frame, size_t len, uint8_t my_addr);
extern int mb_rtu_build_frame(uint8_t addr, const uint8_t *pdu, size_t pdu_len,
			      uint8_t *out, size_t out_size);

#define MY_ADDR 0x11

/* Independent CRC model used only to build test frames. */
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

/* Appends the CRC low byte first ([SL] 2.5.1.2); returns the frame length. */
static size_t seal(uint8_t *f, size_t n)
{
	uint16_t c = model_crc(f, n);

	f[n] = (uint8_t)(c & 0xFF);
	f[n + 1] = (uint8_t)(c >> 8);
	return n + 2;
}

static uint8_t big[300];
static uint8_t out[300];

/* "returns the Modbus RTU CRC ... ("123456789" -> 0x4B37)" + [SL] 6.2.2 */
ZTEST(modbus_001, test_1_crc_known_vectors)
{
	static const uint8_t ascii[] = "123456789";
	static const uint8_t spec_req[] = {0x11, 0x03, 0x00, 0x6B, 0x00, 0x03};
	static const uint8_t req2[] = {0x01, 0x03, 0x00, 0x00, 0x00, 0x0A};

	zassert_equal(mb_crc16(ascii, 9), 0x4B37, "CRC(\"123456789\") = 0x%04x",
		      mb_crc16(ascii, 9));
	zassert_equal(mb_crc16(spec_req, sizeof(spec_req)), 0x8776,
		      "CRC(11 03 00 6B 00 03) = 0x%04x", mb_crc16(spec_req, sizeof(spec_req)));
	zassert_equal(mb_crc16(req2, sizeof(req2)), 0xCDC5,
		      "CRC(01 03 00 00 00 0A) = 0x%04x", mb_crc16(req2, sizeof(req2)));
	/* [SL] 6.2.2: the register is preloaded with 0xFFFF; no bytes leave it there */
	zassert_equal(mb_crc16(ascii, 0), 0xFFFF, "CRC of 0 bytes = 0x%04x",
		      mb_crc16(ascii, 0));
}

/* [SL] 6.2.2: the CRC covers every byte value, any length */
ZTEST(modbus_001, test_2_crc_long_buffer)
{
	for (size_t i = 0; i < 256; i++) {
		big[i] = (uint8_t)(i * 37 + 11);
	}
	for (size_t n = 1; n <= 256; n += 51) {
		zassert_equal(mb_crc16(big, n), model_crc(big, n), "CRC over %u bytes",
			      (unsigned)n);
	}
}

/* Requirement 2: a valid frame for my_addr -> MB_FRAME_UNICAST, with the CRC
 * low-order byte first on the wire ([SL] 2.5.1.2).
 */
ZTEST(modbus_001, test_3_valid_unicast_frame)
{
	static const uint8_t f[] = {0x11, 0x03, 0x00, 0x6B, 0x00, 0x03, 0x76, 0x87};

	zassert_equal(mb_rtu_check_frame(f, sizeof(f), MY_ADDR), MB_FRAME_UNICAST,
		      "spec example frame 11 03 00 6B 00 03 76 87 rejected");
}

/* [SL] 2.5.1.2: the CRC is sent low byte first, so the high-first order is a
 * CRC error.
 */
ZTEST(modbus_001, test_4_crc_high_byte_first_rejected)
{
	static const uint8_t f[] = {0x11, 0x03, 0x00, 0x6B, 0x00, 0x03, 0x87, 0x76};

	zassert_equal(mb_rtu_check_frame(f, sizeof(f), MY_ADDR), MB_ERR_CRC,
		      "CRC with its bytes swapped was not a CRC error");
}

/* Requirement 2: any corrupted bit -> MB_ERR_CRC */
ZTEST(modbus_001, test_5_single_bit_errors_detected)
{
	uint8_t f[8];

	for (int byte = 0; byte < 8; byte++) {
		for (int bit = 0; bit < 8; bit++) {
			static const uint8_t good[] = {0x11, 0x03, 0x00, 0x6B,
						       0x00, 0x03, 0x76, 0x87};
			int r;

			memcpy(f, good, sizeof(f));
			f[byte] ^= (uint8_t)(1U << bit);
			r = mb_rtu_check_frame(f, sizeof(f), MY_ADDR);
			zassert_equal(r, MB_ERR_CRC, "bit %d of byte %d flipped: got %d", bit,
				      byte, r);
		}
	}
}

/* Requirement 2 + [SL] 2.2: address 0 is broadcast */
ZTEST(modbus_001, test_6_broadcast_frame)
{
	uint8_t f[16] = {0x00, 0x05, 0x00, 0x00, 0xFF, 0x00};
	size_t n = seal(f, 6);

	zassert_equal(mb_rtu_check_frame(f, n, MY_ADDR), MB_FRAME_BROADCAST,
		      "broadcast write coil frame not reported as broadcast");
}

/* Requirement 2: other individual and reserved addresses -> MB_ERR_NOT_FOR_US */
ZTEST(modbus_001, test_7_other_addresses_not_for_us)
{
	static const uint8_t addrs[] = {0x12, 0x01, 0xF7, 0xF8, 0xFF};

	for (size_t i = 0; i < ARRAY_SIZE(addrs); i++) {
		uint8_t f[16] = {addrs[i], 0x03, 0x00, 0x6B, 0x00, 0x03};
		size_t n = seal(f, 6);

		zassert_equal(mb_rtu_check_frame(f, n, MY_ADDR), MB_ERR_NOT_FOR_US,
			      "frame for address %u accepted by server %u", addrs[i], MY_ADDR);
	}
	/* the same frame is accepted by the server it is addressed to */
	{
		uint8_t f[16] = {0xF7, 0x03, 0x00, 0x6B, 0x00, 0x03};
		size_t n = seal(f, 6);

		zassert_equal(mb_rtu_check_frame(f, n, 0xF7), MB_FRAME_UNICAST,
			      "frame for server 247 rejected by server 247");
	}
}

/* Requirement 2: too short = cannot hold address + function code + CRC
 * (4 bytes; [AP] 4.1 a function code alone is a PDU).
 */
ZTEST(modbus_001, test_8_minimum_length)
{
	uint8_t f[8] = {MY_ADDR, 0x07};
	size_t n = seal(f, 2);

	zassert_equal(mb_rtu_check_frame(f, n, MY_ADDR), MB_FRAME_UNICAST,
		      "4-byte frame (address, FC 0x07, CRC) rejected");
	zassert_equal(mb_rtu_check_frame(f, 3, MY_ADDR), MB_ERR_LENGTH, "3-byte frame");
	zassert_equal(mb_rtu_check_frame(f, 2, MY_ADDR), MB_ERR_LENGTH, "2-byte frame");
	zassert_equal(mb_rtu_check_frame(f, 1, MY_ADDR), MB_ERR_LENGTH, "1-byte frame");
	zassert_equal(mb_rtu_check_frame(NULL, 0, MY_ADDR), MB_ERR_LENGTH, "empty frame");
}

/* Requirement 2 + [SL] 2.5.1: maximum RTU frame is 256 bytes */
ZTEST(modbus_001, test_9_maximum_length)
{
	size_t n;

	big[0] = MY_ADDR;
	big[1] = 0x10;
	for (size_t i = 2; i < 254; i++) {
		big[i] = (uint8_t)i;
	}
	n = seal(big, 254);
	zassert_equal(n, 256, "test setup");
	zassert_equal(mb_rtu_check_frame(big, n, MY_ADDR), MB_FRAME_UNICAST,
		      "256-byte frame rejected");

	big[254] = 0x5A;
	n = seal(big, 255);
	zassert_equal(mb_rtu_check_frame(big, n, MY_ADDR), MB_ERR_LENGTH,
		      "257-byte frame with a valid CRC accepted");
}

/* Requirement 2: "Check in this order and return the first failure" */
ZTEST(modbus_001, test_10_check_order)
{
	/* bad CRC on a 3-byte frame: length comes first */
	static const uint8_t shortbad[] = {MY_ADDR, 0x07, 0x00};
	/* bad CRC on a frame for another server: CRC comes before the address */
	static const uint8_t otherbad[] = {0x12, 0x03, 0x00, 0x6B, 0x00, 0x03, 0x00, 0x00};

	zassert_equal(mb_rtu_check_frame(shortbad, 3, MY_ADDR), MB_ERR_LENGTH,
		      "short frame not reported as a length error");
	zassert_equal(mb_rtu_check_frame(otherbad, 8, MY_ADDR), MB_ERR_CRC,
		      "corrupt frame for another address not reported as a CRC error");
}

/* Requirement 3: address + PDU + CRC (low byte first) */
ZTEST(modbus_001, test_11_build_spec_frame)
{
	static const uint8_t pdu[] = {0x03, 0x00, 0x6B, 0x00, 0x03};
	static const uint8_t want[] = {0x11, 0x03, 0x00, 0x6B, 0x00, 0x03, 0x76, 0x87};
	int n;

	memset(out, 0xAA, sizeof(out));
	n = mb_rtu_build_frame(0x11, pdu, sizeof(pdu), out, sizeof(out));
	zassert_equal(n, 8, "build returned %d", n);
	zassert_mem_equal(out, want, sizeof(want), "frame bytes differ from 11 03 00 6B 00 03 76 87");
	zassert_equal(mb_rtu_check_frame(out, 8, 0x11), MB_FRAME_UNICAST, "round trip");
}

/* Requirement 3: broadcast and individual addresses are valid, 248..255 are
 * reserved ([SL] 2.2) -> MB_ERR_ADDR
 */
ZTEST(modbus_001, test_12_build_addresses)
{
	static const uint8_t pdu[] = {0x06, 0x00, 0x01, 0x00, 0x03};
	int n;

	n = mb_rtu_build_frame(0, pdu, sizeof(pdu), out, sizeof(out));
	zassert_equal(n, 8, "broadcast build returned %d", n);
	zassert_equal(mb_rtu_check_frame(out, 8, MY_ADDR), MB_FRAME_BROADCAST, "broadcast round trip");
	n = mb_rtu_build_frame(247, pdu, sizeof(pdu), out, sizeof(out));
	zassert_equal(n, 8, "address 247 build returned %d", n);
	zassert_equal(mb_rtu_build_frame(248, pdu, sizeof(pdu), out, sizeof(out)), MB_ERR_ADDR,
		      "reserved address 248 accepted");
	zassert_equal(mb_rtu_build_frame(255, pdu, sizeof(pdu), out, sizeof(out)), MB_ERR_ADDR,
		      "reserved address 255 accepted");
}

/* Requirement 3: empty PDU, > 256-byte frame ([AP] max PDU 253), too small
 * output buffer -> MB_ERR_LENGTH
 */
ZTEST(modbus_001, test_13_build_lengths)
{
	static const uint8_t pdu1[] = {0x07};
	int n;

	for (size_t i = 0; i < 260; i++) {
		big[i] = (uint8_t)(i ^ 0x5A);
	}
	big[0] = 0x10;

	zassert_equal(mb_rtu_build_frame(MY_ADDR, pdu1, 0, out, sizeof(out)), MB_ERR_LENGTH,
		      "empty PDU accepted");

	n = mb_rtu_build_frame(MY_ADDR, pdu1, 1, out, sizeof(out));
	zassert_equal(n, 4, "1-byte PDU: returned %d", n);
	zassert_equal(mb_rtu_check_frame(out, 4, MY_ADDR), MB_FRAME_UNICAST, "1-byte PDU round trip");

	n = mb_rtu_build_frame(MY_ADDR, big, 253, out, sizeof(out));
	zassert_equal(n, 256, "253-byte PDU: returned %d", n);
	zassert_equal(mb_rtu_check_frame(out, 256, MY_ADDR), MB_FRAME_UNICAST,
		      "256-byte frame round trip");

	zassert_equal(mb_rtu_build_frame(MY_ADDR, big, 254, out, sizeof(out)), MB_ERR_LENGTH,
		      "254-byte PDU (257-byte frame) accepted");

	zassert_equal(mb_rtu_build_frame(MY_ADDR, big, 5, out, 7), MB_ERR_LENGTH,
		      "8-byte frame built into a 7-byte buffer");
	n = mb_rtu_build_frame(MY_ADDR, big, 5, out, 8);
	zassert_equal(n, 8, "8-byte frame into an 8-byte buffer: returned %d", n);
}

ZTEST_SUITE(modbus_001, NULL, NULL, NULL, NULL, NULL);
