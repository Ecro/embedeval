/*
 * Modbus RTU server request handler (Modbus Application Protocol V1.1b3,
 * Modbus over Serial Line V1.02).
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define MB_SERVER_ADDR     0x11
#define MB_BROADCAST_ADDR  0x00
#define MB_RTU_MIN_FRAME   4
#define MB_RTU_MAX_FRAME   256

#define FC_READ_COILS          0x01
#define FC_READ_HOLDING        0x03
#define FC_READ_INPUT          0x04
#define FC_WRITE_SINGLE_COIL   0x05
#define FC_WRITE_SINGLE_REG    0x06
#define FC_WRITE_MULTIPLE_REGS 0x10

#define EX_ILLEGAL_FUNCTION    0x01
#define EX_ILLEGAL_DATA_ADDR   0x02
#define EX_ILLEGAL_DATA_VALUE  0x03

#define MAX_READ_COILS   2000 /* 0x07D0 */
#define MAX_READ_REGS    125  /* 0x007D */
#define MAX_WRITE_REGS   123  /* 0x007B */

#define NUM_HOLDING 16
#define NUM_INPUT   8
#define NUM_COILS   20

uint16_t holding_regs[NUM_HOLDING];
uint16_t input_regs[NUM_INPUT];
bool coils[NUM_COILS];

static uint16_t crc16(const uint8_t *d, size_t n)
{
	uint16_t crc = 0xFFFF;

	for (size_t i = 0; i < n; i++) {
		crc ^= d[i];
		for (int b = 0; b < 8; b++) {
			crc = (crc & 1U) ? (uint16_t)((crc >> 1) ^ 0xA001U) : (uint16_t)(crc >> 1);
		}
	}
	return crc;
}

static uint16_t get_be16(const uint8_t *p)
{
	return (uint16_t)((p[0] << 8) | p[1]);
}

static void put_be16(uint8_t *p, uint16_t v)
{
	p[0] = (uint8_t)(v >> 8);
	p[1] = (uint8_t)(v & 0xFF);
}

/* addr + qty must stay inside [0, size); computed in 32 bits so 0xFFFF + n
 * does not wrap.
 */
static bool range_ok(uint16_t start, uint16_t qty, uint32_t size)
{
	return (uint32_t)start + (uint32_t)qty <= size;
}

/* Appends the CRC (low byte first) and returns the frame length. */
static int finish(uint8_t *rsp, size_t len)
{
	uint16_t crc = crc16(rsp, len);

	rsp[len] = (uint8_t)(crc & 0xFF);
	rsp[len + 1] = (uint8_t)(crc >> 8);
	return (int)(len + 2);
}

/*
 * Processes one PDU. Returns the response PDU length written to pdu_out
 * (which starts at the function code), or -exception_code.
 */
static int process_pdu(const uint8_t *pdu, size_t pdu_len, uint8_t *pdu_out)
{
	uint8_t fc = pdu[0];
	uint16_t a, q;

	switch (fc) {
	case FC_READ_COILS:
		if (pdu_len != 5) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		a = get_be16(&pdu[1]);
		q = get_be16(&pdu[3]);
		if (q < 1 || q > MAX_READ_COILS) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		if (!range_ok(a, q, NUM_COILS)) {
			return -EX_ILLEGAL_DATA_ADDR;
		}
		pdu_out[0] = fc;
		pdu_out[1] = (uint8_t)((q + 7) / 8);
		memset(&pdu_out[2], 0, pdu_out[1]);
		for (uint16_t i = 0; i < q; i++) {
			if (coils[a + i]) {
				pdu_out[2 + i / 8] |= (uint8_t)(1U << (i % 8));
			}
		}
		return 2 + pdu_out[1];

	case FC_READ_HOLDING:
	case FC_READ_INPUT: {
		const uint16_t *regs = (fc == FC_READ_HOLDING) ? holding_regs : input_regs;
		uint32_t n = (fc == FC_READ_HOLDING) ? NUM_HOLDING : NUM_INPUT;

		if (pdu_len != 5) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		a = get_be16(&pdu[1]);
		q = get_be16(&pdu[3]);
		if (q < 1 || q > MAX_READ_REGS) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		if (!range_ok(a, q, n)) {
			return -EX_ILLEGAL_DATA_ADDR;
		}
		pdu_out[0] = fc;
		pdu_out[1] = (uint8_t)(q * 2);
		for (uint16_t i = 0; i < q; i++) {
			put_be16(&pdu_out[2 + 2 * i], regs[a + i]);
		}
		return 2 + q * 2;
	}

	case FC_WRITE_SINGLE_COIL: {
		uint16_t v;

		if (pdu_len != 5) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		a = get_be16(&pdu[1]);
		v = get_be16(&pdu[3]);
		if (v != 0x0000 && v != 0xFF00) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		if (a >= NUM_COILS) {
			return -EX_ILLEGAL_DATA_ADDR;
		}
		coils[a] = (v == 0xFF00);
		memcpy(pdu_out, pdu, 5);
		return 5;
	}

	case FC_WRITE_SINGLE_REG:
		if (pdu_len != 5) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		a = get_be16(&pdu[1]);
		if (a >= NUM_HOLDING) {
			return -EX_ILLEGAL_DATA_ADDR;
		}
		holding_regs[a] = get_be16(&pdu[3]);
		memcpy(pdu_out, pdu, 5);
		return 5;

	case FC_WRITE_MULTIPLE_REGS: {
		uint8_t bc;

		if (pdu_len < 6) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		a = get_be16(&pdu[1]);
		q = get_be16(&pdu[3]);
		bc = pdu[5];
		if (pdu_len != 6U + bc) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		if (q < 1 || q > MAX_WRITE_REGS || bc != q * 2) {
			return -EX_ILLEGAL_DATA_VALUE;
		}
		if (!range_ok(a, q, NUM_HOLDING)) {
			return -EX_ILLEGAL_DATA_ADDR;
		}
		for (uint16_t i = 0; i < q; i++) {
			holding_regs[a + i] = get_be16(&pdu[6 + 2 * i]);
		}
		pdu_out[0] = fc;
		put_be16(&pdu_out[1], a);
		put_be16(&pdu_out[3], q);
		return 5;
	}

	default:
		return -EX_ILLEGAL_FUNCTION;
	}
}

int mb_server_handle(const uint8_t *req, size_t req_len, uint8_t *rsp, size_t rsp_size)
{
	uint16_t rx_crc;
	uint8_t addr;
	int r;

	if (req == NULL || req_len < MB_RTU_MIN_FRAME || req_len > MB_RTU_MAX_FRAME) {
		return 0;
	}
	rx_crc = (uint16_t)(req[req_len - 2] | (req[req_len - 1] << 8));
	if (crc16(req, req_len - 2) != rx_crc) {
		return 0;
	}
	addr = req[0];
	if (addr != MB_SERVER_ADDR && addr != MB_BROADCAST_ADDR) {
		return 0;
	}
	if (addr == MB_BROADCAST_ADDR) {
		uint8_t fc = req[1];
		uint8_t scratch[MB_RTU_MAX_FRAME];

		/* Only writes are meaningful as broadcasts; never answered. */
		if (fc == FC_WRITE_SINGLE_COIL || fc == FC_WRITE_SINGLE_REG ||
		    fc == FC_WRITE_MULTIPLE_REGS) {
			(void)process_pdu(&req[1], req_len - 3, scratch);
		}
		return 0;
	}

	if (rsp_size < MB_RTU_MAX_FRAME) {
		return 0;
	}

	rsp[0] = addr;
	r = process_pdu(&req[1], req_len - 3, &rsp[1]);
	if (r < 0) {
		rsp[1] = (uint8_t)(req[1] | 0x80);
		rsp[2] = (uint8_t)(-r);
		return finish(rsp, 3);
	}
	return finish(rsp, 1 + (size_t)r);
}

int main(void)
{
	static const uint8_t req[] = {0x11, 0x03, 0x00, 0x00, 0x00, 0x02, 0xC6, 0x9B};
	uint8_t rsp[256];
	int n;

	holding_regs[0] = 0x1234;
	holding_regs[1] = 0x5678;
	n = mb_server_handle(req, sizeof(req), rsp, sizeof(rsp));
	printk("response %d bytes\n", n);
	return 0;
}
