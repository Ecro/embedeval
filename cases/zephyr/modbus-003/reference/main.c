/*
 * Modbus RTU frame delimiting by silent intervals
 * (Modbus over Serial Line V1.02, 2.5.1.1 and the RTU transmission state
 * diagram).
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define MB_RTU_BITS_PER_CHAR 11U  /* start + 8 data + parity/stop + stop */
#define MB_RTU_MAX_FRAME     256U
#define MB_FIXED_BAUD_LIMIT  19200U
#define MB_FIXED_T15_US      750U
#define MB_FIXED_T35_US      1750U

void mb_rx_frame_ready(const uint8_t *frame, size_t len);

enum rx_state {
	RX_INITIAL,   /* after power-up: waiting for t3.5 of silence */
	RX_IDLE,      /* ready for a new frame */
	RX_RECEPTION, /* receiving a frame */
};

static enum rx_state state;
static uint32_t t15_us, t35_us;
static uint32_t last_us;
static uint8_t frame_buf[MB_RTU_MAX_FRAME];
static size_t frame_len;
static bool frame_nok;

int mb_rtu_timing(uint32_t baud, uint32_t *t15, uint32_t *t35)
{
	if (baud == 0U) {
		return -EINVAL;
	}
	if (baud > MB_FIXED_BAUD_LIMIT) {
		*t15 = MB_FIXED_T15_US;
		*t35 = MB_FIXED_T35_US;
		return 0;
	}
	/* 1.5 and 3.5 character times of 11 bits, in us, rounded up:
	 * 1.5 * 11 * 1e6 = 16 500 000, 3.5 * 11 * 1e6 = 38 500 000
	 */
	*t15 = (uint32_t)((16500000ULL + baud - 1U) / baud);
	*t35 = (uint32_t)((38500000ULL + baud - 1U) / baud);
	return 0;
}

static void reset_frame(void)
{
	frame_len = 0;
	frame_nok = false;
}

/* t3.5 of silence has elapsed since the last character. */
static void silence_t35(void)
{
	if (state == RX_RECEPTION && !frame_nok && frame_len > 0) {
		mb_rx_frame_ready(frame_buf, frame_len);
	}
	reset_frame();
	state = RX_IDLE;
}

void mb_rx_init(uint32_t baud, uint32_t now_us)
{
	(void)mb_rtu_timing(baud, &t15_us, &t35_us);
	state = RX_INITIAL;
	last_us = now_us;
	reset_frame();
}

void mb_rx_byte(uint8_t byte, uint32_t t_us)
{
	uint32_t gap = t_us - last_us; /* modulo 2^32: survives the counter wrap */

	last_us = t_us;

	if (gap >= t35_us) {
		silence_t35();
	} else if (state == RX_INITIAL) {
		/* still no t3.5 silence since power-up: restart the wait */
		return;
	} else if (state == RX_RECEPTION && gap > t15_us) {
		frame_nok = true;
	}

	if (state == RX_IDLE) {
		state = RX_RECEPTION;
		reset_frame();
	}

	if (frame_len < MB_RTU_MAX_FRAME) {
		frame_buf[frame_len++] = byte;
	} else {
		frame_nok = true; /* longer than an RTU frame may be */
	}
}

void mb_rx_tick(uint32_t now_us)
{
	if (state != RX_IDLE && (uint32_t)(now_us - last_us) >= t35_us) {
		silence_t35();
	}
}

int main(void)
{
	uint32_t t15, t35;

	if (mb_rtu_timing(9600, &t15, &t35) == 0) {
		printk("9600 baud: t1.5 = %u us, t3.5 = %u us\n", t15, t35);
	}
	return 0;
}
