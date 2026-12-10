/*
 * Receive side of a sync/length/CRC framed serial protocol.
 *
 * The parser keeps the bytes of the current frame candidate, starting at a
 * 0xAA 0x55 pair. When a candidate turns out to be invalid (LEN above 64 or
 * a CRC mismatch) only its first byte is discarded and the rest is scanned
 * again: after a lost or inserted byte, the real start of the next frame can
 * already sit inside the bytes the broken candidate consumed.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/crc.h>
#include <zephyr/sys/printk.h>

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define SYNC1             0xAAu
#define SYNC2             0x55u
#define PROTO_MAX_PAYLOAD 64u
#define HDR_LEN           4u /* sync, sync, LEN, TYPE */
#define CRC_LEN           2u
#define BUF_SIZE          (HDR_LEN + PROTO_MAX_PAYLOAD + CRC_LEN)

void proto_deliver(uint8_t type, const uint8_t *payload, size_t len);

static uint8_t buf[BUF_SIZE];
static size_t fill;

static void drop_front(size_t n)
{
	memmove(buf, buf + n, fill - n);
	fill -= n;
}

/* Consume whatever the buffer allows; returns when more bytes are needed. */
static void scan(void)
{
	for (;;) {
		/* align the buffer on a possible frame start */
		while (fill > 0 && !(buf[0] == SYNC1 && (fill < 2 || buf[1] == SYNC2))) {
			drop_front(1);
		}
		if (fill < HDR_LEN) {
			return;
		}

		size_t len = buf[2];

		if (len > PROTO_MAX_PAYLOAD) {
			drop_front(1);
			continue;
		}

		size_t total = HDR_LEN + len + CRC_LEN;

		if (fill < total) {
			return;
		}

		uint16_t want = crc16_itu_t(0xFFFF, &buf[2], len + 2u);
		uint16_t got = (uint16_t)((buf[HDR_LEN + len] << 8) | buf[HDR_LEN + len + 1u]);

		if (want == got) {
			proto_deliver(buf[3], &buf[HDR_LEN], len);
			drop_front(total);
		} else {
			drop_front(1);
		}
	}
}

void proto_init(void)
{
	fill = 0;
}

void proto_rx(const uint8_t *data, size_t len)
{
	for (size_t i = 0; i < len; i++) {
		/* scan() leaves at most one unresolved candidate (< BUF_SIZE bytes) */
		buf[fill++] = data[i];
		scan();
	}
}

int main(void)
{
	proto_init();
	printk("frame parser ready\n");
	return 0;
}
