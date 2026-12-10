/*
 * Maintenance-protocol command handler.
 *
 * Every field is untrusted: lengths are checked against the datagram before
 * a field is read, ranges are checked without forming OFFSET + COUNT (which
 * wraps around in 32 bits), the response size is checked against resp_cap
 * before anything beyond the 3-byte header is written, and COPY uses
 * memmove because the ranges may overlap.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/byteorder.h>
#include <zephyr/sys/printk.h>

#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define PARAM_AREA_SIZE 512u
uint8_t *param_area(void);

#define CMD_READ  0x01u
#define CMD_WRITE 0x02u
#define CMD_COPY  0x03u

#define ST_OK          0x00u
#define ST_UNKNOWN     0x01u
#define ST_BAD_LENGTH  0x02u
#define ST_OUT_OF_RANGE 0x03u
#define ST_TOO_BIG     0x04u

#define HDR_LEN       2u
#define RESP_HDR_LEN  3u
#define READ_LEN      (HDR_LEN + 4u + 2u)
#define WRITE_HDR_LEN (HDR_LEN + 4u + 2u)
#define COPY_LEN      (HDR_LEN + 4u + 4u + 2u)

/* COUNT bytes from off lie inside the area (no 32-bit wraparound). */
static bool range_ok(uint32_t off, uint32_t cnt)
{
	return off <= PARAM_AREA_SIZE && cnt <= PARAM_AREA_SIZE - off;
}

static uint8_t do_read(const uint8_t *req, size_t req_len, uint8_t *resp, size_t resp_cap,
		       size_t *data_len)
{
	if (req_len != READ_LEN) {
		return ST_BAD_LENGTH;
	}
	uint32_t off = sys_get_le32(&req[2]);
	uint16_t cnt = sys_get_le16(&req[6]);

	if (!range_ok(off, cnt)) {
		return ST_OUT_OF_RANGE;
	}
	if ((size_t)cnt > resp_cap - RESP_HDR_LEN) {
		return ST_TOO_BIG;
	}
	memcpy(&resp[RESP_HDR_LEN], param_area() + off, cnt);
	*data_len = cnt;
	return ST_OK;
}

static uint8_t do_write(const uint8_t *req, size_t req_len)
{
	if (req_len < WRITE_HDR_LEN) {
		return ST_BAD_LENGTH;
	}
	uint32_t off = sys_get_le32(&req[2]);
	uint16_t cnt = sys_get_le16(&req[6]);

	if (req_len - WRITE_HDR_LEN != (size_t)cnt) {
		return ST_BAD_LENGTH;
	}
	if (!range_ok(off, cnt)) {
		return ST_OUT_OF_RANGE;
	}
	memcpy(param_area() + off, &req[WRITE_HDR_LEN], cnt);
	return ST_OK;
}

static uint8_t do_copy(const uint8_t *req, size_t req_len)
{
	if (req_len != COPY_LEN) {
		return ST_BAD_LENGTH;
	}
	uint32_t src = sys_get_le32(&req[2]);
	uint32_t dst = sys_get_le32(&req[6]);
	uint16_t cnt = sys_get_le16(&req[10]);

	if (!range_ok(src, cnt) || !range_ok(dst, cnt)) {
		return ST_OUT_OF_RANGE;
	}
	memmove(param_area() + dst, param_area() + src, cnt);
	return ST_OK;
}

int cmd_handle(const uint8_t *req, size_t req_len, uint8_t *resp, size_t resp_cap)
{
	size_t data_len = 0;
	uint8_t status;

	if (req_len < HDR_LEN) {
		return 0;
	}
	if (resp_cap < RESP_HDR_LEN) {
		return -ENOBUFS;
	}

	switch (req[0]) {
	case CMD_READ:
		status = do_read(req, req_len, resp, resp_cap, &data_len);
		break;
	case CMD_WRITE:
		status = do_write(req, req_len);
		break;
	case CMD_COPY:
		status = do_copy(req, req_len);
		break;
	default:
		status = ST_UNKNOWN;
		break;
	}

	resp[0] = (uint8_t)(req[0] | 0x80u);
	resp[1] = req[1];
	resp[2] = status;
	return (int)(RESP_HDR_LEN + data_len);
}

int main(void)
{
	printk("maintenance command handler ready\n");
	return 0;
}
