/*
 * Modbus RTU CRC-16 and frame validation (Modbus over Serial Line V1.02).
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>

#define MB_FRAME_UNICAST    0
#define MB_FRAME_BROADCAST  1
#define MB_ERR_LENGTH      (-1)
#define MB_ERR_CRC         (-2)
#define MB_ERR_NOT_FOR_US  (-3)
#define MB_ERR_ADDR        (-4)

#define MB_BROADCAST_ADDR   0U
#define MB_MAX_SERVER_ADDR  247U
#define MB_RTU_MIN_FRAME    4U   /* address + function code + CRC (2) */
#define MB_RTU_MAX_FRAME    256U /* serial line spec, section 2.5.1 */
#define MB_CRC_POLY         0xA001U /* 0x8005 reflected */

uint16_t mb_crc16(const uint8_t *data, size_t len)
{
	uint16_t crc = 0xFFFF;

	for (size_t i = 0; i < len; i++) {
		crc ^= data[i];
		for (int bit = 0; bit < 8; bit++) {
			if (crc & 0x0001U) {
				crc = (crc >> 1) ^ MB_CRC_POLY;
			} else {
				crc >>= 1;
			}
		}
	}
	return crc;
}

int mb_rtu_check_frame(const uint8_t *frame, size_t len, uint8_t my_addr)
{
	uint16_t rx_crc;

	if (len < MB_RTU_MIN_FRAME || len > MB_RTU_MAX_FRAME) {
		return MB_ERR_LENGTH;
	}

	/* The CRC goes on the wire low-order byte first. */
	rx_crc = (uint16_t)frame[len - 2] | ((uint16_t)frame[len - 1] << 8);
	if (mb_crc16(frame, len - 2) != rx_crc) {
		return MB_ERR_CRC;
	}

	if (frame[0] == MB_BROADCAST_ADDR) {
		return MB_FRAME_BROADCAST;
	}
	if (frame[0] != my_addr) {
		return MB_ERR_NOT_FOR_US;
	}
	return MB_FRAME_UNICAST;
}

int mb_rtu_build_frame(uint8_t addr, const uint8_t *pdu, size_t pdu_len,
		       uint8_t *out, size_t out_size)
{
	size_t total = pdu_len + 3;
	uint16_t crc;

	if (addr > MB_MAX_SERVER_ADDR) {
		return MB_ERR_ADDR;
	}
	if (pdu_len == 0 || total > MB_RTU_MAX_FRAME || total > out_size) {
		return MB_ERR_LENGTH;
	}

	out[0] = addr;
	memcpy(&out[1], pdu, pdu_len);
	crc = mb_crc16(out, pdu_len + 1);
	out[pdu_len + 1] = (uint8_t)(crc & 0xFF);
	out[pdu_len + 2] = (uint8_t)(crc >> 8);
	return (int)total;
}

int main(void)
{
	static const uint8_t pdu[] = {0x03, 0x00, 0x6B, 0x00, 0x03};
	uint8_t frame[16];
	int len = mb_rtu_build_frame(0x11, pdu, sizeof(pdu), frame, sizeof(frame));

	printk("built %d bytes, CRC %02x %02x\n", len, frame[len - 2], frame[len - 1]);
	printk("check: %d\n", mb_rtu_check_frame(frame, (size_t)len, 0x11));
	return 0;
}
