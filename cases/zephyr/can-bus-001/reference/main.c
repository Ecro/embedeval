/*
 * CAN receive module: accepts standard data frames 0x120..0x12B, defers the
 * work from the RX callback to a processing thread through a message queue.
 */

#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/can.h>
#include <errno.h>
#include <string.h>

#define ID_FIRST 0x120U
#define ID_LAST  0x12BU
#define NUM_IDS  (ID_LAST - ID_FIRST + 1U)

/* One mask filter covers 0x120..0x12F; 0x12C..0x12F are rejected in software. */
#define FILTER_ID   0x120U
#define FILTER_MASK 0x7F0U

#define RX_QUEUE_DEPTH 16
#define PROC_STACK_SIZE 1024
#define PROC_PRIORITY 5

struct id_stats {
	uint32_t count;
	uint8_t len;
	uint8_t data[CAN_MAX_DLEN];
};

static const struct device *const can_dev = DEVICE_DT_GET(DT_CHOSEN(zephyr_canbus));

K_MSGQ_DEFINE(rx_msgq, sizeof(struct can_frame), RX_QUEUE_DEPTH, 4);
K_MUTEX_DEFINE(stats_lock);
K_THREAD_STACK_DEFINE(proc_stack, PROC_STACK_SIZE);

static struct k_thread proc_thread_data;
static struct id_stats stats[NUM_IDS];
static uint32_t total_count;

static void rx_callback(const struct device *dev, struct can_frame *frame, void *user_data)
{
	ARG_UNUSED(dev);
	ARG_UNUSED(user_data);

	if ((frame->flags & CAN_FRAME_RTR) != 0U) {
		return;
	}
	if ((frame->flags & CAN_FRAME_IDE) != 0U) {
		return;
	}
	if (frame->id < ID_FIRST || frame->id > ID_LAST) {
		return;
	}

	/* never block here; a full queue drops the frame */
	(void)k_msgq_put(&rx_msgq, frame, K_NO_WAIT);
}

static void proc_thread(void *p1, void *p2, void *p3)
{
	struct can_frame frame;

	ARG_UNUSED(p1);
	ARG_UNUSED(p2);
	ARG_UNUSED(p3);

	for (;;) {
		if (k_msgq_get(&rx_msgq, &frame, K_FOREVER) != 0) {
			continue;
		}

		uint8_t len = can_dlc_to_bytes(frame.dlc);
		struct id_stats *s = &stats[frame.id - ID_FIRST];

		if (len > CAN_MAX_DLEN) {
			len = CAN_MAX_DLEN;
		}

		k_mutex_lock(&stats_lock, K_FOREVER);
		s->count++;
		total_count++;
		s->len = len;
		memcpy(s->data, frame.data, len);
		k_mutex_unlock(&stats_lock);
	}
}

int can_app_init(void)
{
	const struct can_filter filter = {
		.id = FILTER_ID,
		.mask = FILTER_MASK,
		.flags = 0U,
	};
	int ret;

	if (!device_is_ready(can_dev)) {
		return -ENODEV;
	}

	k_thread_create(&proc_thread_data, proc_stack, K_THREAD_STACK_SIZEOF(proc_stack),
			proc_thread, NULL, NULL, NULL, PROC_PRIORITY, 0, K_NO_WAIT);
	k_thread_name_set(&proc_thread_data, "can_proc");

	ret = can_add_rx_filter(can_dev, rx_callback, NULL, &filter);
	if (ret < 0) {
		return ret;
	}

	return 0;
}

uint32_t can_app_rx_count(uint32_t id)
{
	uint32_t count;

	if (id < ID_FIRST || id > ID_LAST) {
		return 0;
	}

	k_mutex_lock(&stats_lock, K_FOREVER);
	count = stats[id - ID_FIRST].count;
	k_mutex_unlock(&stats_lock);

	return count;
}

uint32_t can_app_rx_total(void)
{
	uint32_t total;

	k_mutex_lock(&stats_lock, K_FOREVER);
	total = total_count;
	k_mutex_unlock(&stats_lock);

	return total;
}

int can_app_last_payload(uint32_t id, uint8_t *data, uint8_t *len)
{
	int ret = 0;

	if (id < ID_FIRST || id > ID_LAST) {
		return -EINVAL;
	}

	k_mutex_lock(&stats_lock, K_FOREVER);
	const struct id_stats *s = &stats[id - ID_FIRST];

	if (s->count == 0U) {
		ret = -ENOENT;
	} else {
		memcpy(data, s->data, s->len);
		*len = s->len;
	}
	k_mutex_unlock(&stats_lock);

	return ret;
}
