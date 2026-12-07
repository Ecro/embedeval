/* Hidden behaviour tests for memory-opt-012 (not shown to the model). */
#include <zephyr/ztest.h>
#include <stddef.h>
#include <stdint.h>

uint16_t crc16_ccitt_calc(const uint8_t *data, size_t len);

/* Independent bit-at-a-time CRC-16/CCITT-FALSE for comparison. */
static uint16_t oracle(const uint8_t *d, size_t n)
{
	uint16_t crc = 0xFFFF;

	while (n--) {
		for (int b = 7; b >= 0; b--) {
			bool top = ((crc >> 15) ^ (*d >> b)) & 1;

			crc = (uint16_t)(crc << 1);
			if (top) {
				crc ^= 0x1021;
			}
		}
		d++;
	}
	return crc;
}

ZTEST(crc16, test_check_value)
{
	static const uint8_t check[] = "123456789";

	/* the catalogue check value of CRC-16/CCITT-FALSE */
	zassert_equal(crc16_ccitt_calc(check, 9), 0x29B1, "CRC(\"123456789\") = 0x%04x",
		      crc16_ccitt_calc(check, 9));
}

ZTEST(crc16, test_empty_and_single_bytes)
{
	static const uint8_t zero = 0x00, ff = 0xFF, a = 'A';

	zassert_equal(crc16_ccitt_calc(&zero, 0), 0xFFFF, "empty input must give the initial value");
	zassert_equal(crc16_ccitt_calc(&zero, 1), 0xE1F0);
	zassert_equal(crc16_ccitt_calc(&ff, 1), 0xFF00);
	zassert_equal(crc16_ccitt_calc(&a, 1), 0xB915);
}

ZTEST(crc16, test_long_buffers_match_oracle)
{
	static uint8_t buf[1100];
	uint32_t x = 0x12345678;

	for (size_t i = 0; i < sizeof(buf); i++) {
		x = x * 1103515245u + 12345u;
		buf[i] = (uint8_t)(x >> 16);
	}
	/* lengths past 255 catch an 8-bit loop counter */
	static const size_t lens[] = {2, 16, 255, 256, 257, 1000, 1100};

	for (size_t i = 0; i < ARRAY_SIZE(lens); i++) {
		zassert_equal(crc16_ccitt_calc(buf, lens[i]), oracle(buf, lens[i]),
			      "wrong CRC over %u bytes", (unsigned int)lens[i]);
	}
}

ZTEST_SUITE(crc16, NULL, NULL, NULL, NULL, NULL);
