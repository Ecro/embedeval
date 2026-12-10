/*
 * ISO 15765-2 (ISO-TP) sender over classic CAN, normal addressing.
 * Tx (SF/FF/CF) on 0x7E0, Flow Control received on 0x7E8, DLC 8, pad 0xCC.
 */

#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/can.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/util.h>
#include <errno.h>
#include <string.h>

#define ISOTP_TX_ID 0x7E0U
#define ISOTP_FC_ID 0x7E8U
#define ISOTP_PAD   0xCCU

#define ISOTP_MAX_LEN 4095U
#define SF_MAX_DATA   7U
#define FF_DATA       6U
#define CF_DATA       7U

#define PCI_SF 0x0U
#define PCI_FF 0x1U
#define PCI_CF 0x2U
#define PCI_FC 0x3U

#define FS_CTS   0x0U
#define FS_WAIT  0x1U
#define FS_OVFLW 0x2U

#define N_BS_MS      1000
#define MAX_WAIT_FCS 3

struct fc_info {
	uint8_t fs;
	uint8_t bs;
	uint8_t stmin;
};

static const struct device *const can_dev = DEVICE_DT_GET(DT_CHOSEN(zephyr_canbus));

K_MSGQ_DEFINE(fc_msgq, sizeof(struct fc_info), 4, 1);
static atomic_t awaiting_fc;

static void fc_rx_callback(const struct device *dev, struct can_frame *frame, void *user_data)
{
	struct fc_info fc;

	ARG_UNUSED(dev);
	ARG_UNUSED(user_data);

	if ((frame->flags & (CAN_FRAME_IDE | CAN_FRAME_RTR)) != 0U || frame->id != ISOTP_FC_ID) {
		return;
	}
	if (can_dlc_to_bytes(frame->dlc) < 3U || (frame->data[0] >> 4) != PCI_FC) {
		return; /* not a Flow Control frame */
	}
	if (!atomic_get(&awaiting_fc)) {
		return; /* unexpected FC: ignored */
	}

	fc.fs = frame->data[0] & 0x0FU;
	fc.bs = frame->data[1];
	fc.stmin = frame->data[2];
	(void)k_msgq_put(&fc_msgq, &fc, K_NO_WAIT);
}

/* Flow Control is only accepted between arm_fc() and disarm_fc(). */
static void arm_fc(void)
{
	k_msgq_purge(&fc_msgq);
	atomic_set(&awaiting_fc, 1);
}

static void disarm_fc(void)
{
	atomic_set(&awaiting_fc, 0);
	k_msgq_purge(&fc_msgq);
}

static uint32_t stmin_to_us(uint8_t stmin)
{
	if (stmin <= 0x7FU) {
		return (uint32_t)stmin * 1000U;
	}
	if (stmin >= 0xF1U && stmin <= 0xF9U) {
		return (uint32_t)(stmin - 0xF0U) * 100U;
	}
	/* reserved values: use the longest STmin, 127 ms */
	return 127000U;
}

static int send_frame(const uint8_t *pdu, size_t n)
{
	struct can_frame frame = {
		.id = ISOTP_TX_ID,
		.flags = 0U,
		.dlc = 8U,
	};

	memset(frame.data, ISOTP_PAD, 8);
	memcpy(frame.data, pdu, n);

	return can_send(can_dev, &frame, K_MSEC(N_BS_MS), NULL, NULL);
}

/* Wait for CTS; WAIT restarts N_Bs; returns 0 or a negative errno. */
static int wait_flow_control(struct fc_info *fc)
{
	int waits = 0;

	for (;;) {
		if (k_msgq_get(&fc_msgq, fc, K_MSEC(N_BS_MS)) != 0) {
			return -ETIMEDOUT;
		}

		switch (fc->fs) {
		case FS_CTS:
			return 0;
		case FS_WAIT:
			if (++waits > MAX_WAIT_FCS) {
				return -EBUSY;
			}
			break;
		case FS_OVFLW:
			return -EOVERFLOW;
		default:
			return -EPROTO;
		}
	}
}

static void separation_delay(uint32_t us)
{
	if (us == 0U) {
		return;
	}
	k_sleep(K_USEC(us));
}

int isotp_init(void)
{
	const struct can_filter filter = {
		.id = ISOTP_FC_ID,
		.mask = CAN_STD_ID_MASK,
		.flags = 0U,
	};
	int ret;

	if (!device_is_ready(can_dev)) {
		return -ENODEV;
	}

	ret = can_add_rx_filter(can_dev, fc_rx_callback, NULL, &filter);
	return ret < 0 ? ret : 0;
}

int isotp_send(const uint8_t *data, size_t len)
{
	uint8_t pdu[8];
	struct fc_info fc;
	size_t sent;
	uint8_t sn = 1U;
	uint8_t block_size;
	uint8_t in_block = 0U;
	uint32_t stmin_us;
	int ret;

	if (len == 0U || len > ISOTP_MAX_LEN || data == NULL) {
		return -EINVAL;
	}

	if (len <= SF_MAX_DATA) {
		pdu[0] = (uint8_t)((PCI_SF << 4) | len);
		memcpy(&pdu[1], data, len);
		return send_frame(pdu, 1U + len);
	}

	/* First Frame: 12-bit FF_DL */
	pdu[0] = (uint8_t)((PCI_FF << 4) | ((len >> 8) & 0x0FU));
	pdu[1] = (uint8_t)(len & 0xFFU);
	memcpy(&pdu[2], data, FF_DATA);
	sent = FF_DATA;

	arm_fc();
	ret = send_frame(pdu, 8U);
	if (ret == 0) {
		ret = wait_flow_control(&fc);
	}
	disarm_fc();
	if (ret != 0) {
		return ret;
	}
	block_size = fc.bs;
	stmin_us = stmin_to_us(fc.stmin);

	while (sent < len) {
		size_t n = MIN(CF_DATA, len - sent);
		bool last = (sent + n == len);
		bool block_end = !last && block_size != 0U && (in_block + 1U == block_size);

		pdu[0] = (uint8_t)((PCI_CF << 4) | sn);
		memcpy(&pdu[1], &data[sent], n);

		if (block_end) {
			arm_fc();
		}
		ret = send_frame(pdu, 1U + n);
		if (ret != 0) {
			disarm_fc();
			return ret;
		}
		sent += n;
		sn = (sn + 1U) & 0x0FU;
		in_block++;

		if (last) {
			break;
		}

		if (block_end) {
			ret = wait_flow_control(&fc);
			disarm_fc();
			if (ret != 0) {
				return ret;
			}
			block_size = fc.bs;
			stmin_us = stmin_to_us(fc.stmin);
			in_block = 0U;
			continue;
		}

		separation_delay(stmin_us);
	}

	return 0;
}
