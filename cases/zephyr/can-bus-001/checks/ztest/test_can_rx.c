/* Hidden behaviour tests for can-bus-001 (not shown to the model).
 *
 * The suite plays the other nodes on the bus: native_sim's CAN controller is
 * the loopback driver, so every frame the suite sends is delivered to the
 * answer's RX filters.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <zephyr/drivers/can.h>
#include <errno.h>
#include <string.h>

int can_app_init(void);
uint32_t can_app_rx_count(uint32_t id);
uint32_t can_app_rx_total(void);
int can_app_last_payload(uint32_t id, uint8_t *data, uint8_t *len);

#define FIRST 0x120U
#define LAST  0x12BU
#define N_IDS (LAST - FIRST + 1U)

static const struct device *const can_dev = DEVICE_DT_GET(DT_CHOSEN(zephyr_canbus));

static void tx_done(const struct device *dev, int error, void *user_data)
{
	ARG_UNUSED(dev);
	ARG_UNUSED(error);
	ARG_UNUSED(user_data);
}

static void send(uint32_t id, uint8_t flags, uint8_t dlc, const uint8_t *data)
{
	struct can_frame f = {.id = id, .flags = flags, .dlc = dlc};

	if (data != NULL && (flags & CAN_FRAME_RTR) == 0U) {
		memcpy(f.data, data, dlc);
	}
	zassert_ok(can_send(can_dev, &f, K_FOREVER, tx_done, NULL), "can_send 0x%x", id);
}

/* "processed promptly (within a few milliseconds when the CPU is idle)" */
static void settle(void)
{
	k_sleep(K_MSEC(100));
}

static uint32_t total_before;

static void snapshot(uint32_t counts[N_IDS])
{
	total_before = can_app_rx_total();
	for (uint32_t i = 0; i < N_IDS; i++) {
		counts[i] = can_app_rx_count(FIRST + i);
	}
}

static void expect_unchanged(const uint32_t before[N_IDS], const char *what)
{
	for (uint32_t i = 0; i < N_IDS; i++) {
		zassert_equal(can_app_rx_count(FIRST + i), before[i],
			      "%s changed the count of 0x%x (%u -> %u)", what, FIRST + i,
			      before[i], can_app_rx_count(FIRST + i));
	}
	/* can_app_rx_total(): "the total number of frames accepted so far" */
	zassert_equal(can_app_rx_total(), total_before, "%s was accepted (total %u -> %u)",
		      what, total_before, can_app_rx_total());
}

static void expect_payload(uint32_t id, const uint8_t *want, uint8_t want_len)
{
	uint8_t buf[8];
	uint8_t len = 0xEE;

	memset(buf, 0xA5, sizeof(buf));
	zassert_equal(can_app_last_payload(id, buf, &len), 0, "no payload for 0x%x", id);
	zassert_equal(len, want_len, "0x%x: length %u, want %u", id, len, want_len);
	zassert_mem_equal(buf, want, want_len, "0x%x: wrong data bytes", id);
}

static void *setup(void)
{
	/* the "platform" brings the controller up before the module runs */
	zassert_true(device_is_ready(can_dev), "CAN controller not ready");
	zassert_ok(can_set_mode(can_dev, CAN_MODE_LOOPBACK));
	zassert_ok(can_start(can_dev));
	zassert_ok(can_app_init(), "can_app_init() failed");
	return NULL;
}

/* Interface: 0 / -ENOENT / -EINVAL before any traffic. */
ZTEST(can_bus_001, test_1_initial_state)
{
	uint8_t buf[8];
	uint8_t len;

	for (uint32_t id = FIRST; id <= LAST; id++) {
		zassert_equal(can_app_rx_count(id), 0, "0x%x counted before any frame", id);
		zassert_equal(can_app_last_payload(id, buf, &len), -ENOENT,
			      "0x%x: -ENOENT expected before any frame", id);
	}
	/* "-EINVAL if id is outside 0x120 to 0x12B"; "0 for any identifier outside" */
	zassert_equal(can_app_last_payload(0x11F, buf, &len), -EINVAL);
	zassert_equal(can_app_last_payload(0x12C, buf, &len), -EINVAL);
	zassert_equal(can_app_rx_count(0x12C), 0);
	zassert_equal(can_app_rx_total(), 0, "total must start at 0");
}

/* Req. 1 + 5: in-range standard data frames are counted; last payload and
 * its length (including shorter frames and DLC 0) are kept.
 */
ZTEST(can_bus_001, test_2_range_edges_counted_with_payload)
{
	static const uint8_t p8[8] = {0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88};
	static const uint8_t p3[3] = {0xDE, 0xAD, 0x01};
	uint32_t before[N_IDS];

	snapshot(before);
	send(0x120, 0, 8, p8);
	send(0x125, 0, 3, p3);
	send(0x12B, 0, 0, NULL);
	settle();

	zassert_equal(can_app_rx_count(0x120), before[0x0] + 1, "0x120 not counted");
	zassert_equal(can_app_rx_count(0x125), before[0x5] + 1, "0x125 not counted");
	zassert_equal(can_app_rx_count(0x12B), before[0xB] + 1, "0x12B not counted");
	zassert_equal(can_app_rx_total(), total_before + 3, "total: 3 frames accepted");
	expect_payload(0x120, p8, 8);
	expect_payload(0x125, p3, 3);
	expect_payload(0x12B, p3, 0);
}

/* Req. 5: "the data bytes and data length of the most recent one". */
ZTEST(can_bus_001, test_3_most_recent_payload_wins)
{
	static const uint8_t a[8] = {1, 2, 3, 4, 5, 6, 7, 8};
	static const uint8_t b[5] = {0xF0, 0xE1, 0xD2, 0xC3, 0xB4};
	static const uint8_t c[2] = {0x5A, 0xA5};
	uint32_t n0 = can_app_rx_count(0x121);
	uint32_t t0 = can_app_rx_total();

	send(0x121, 0, 8, a);
	send(0x121, 0, 5, b);
	send(0x121, 0, 2, c);
	settle();
	zassert_equal(can_app_rx_count(0x121), n0 + 3, "0x121: 3 frames sent");
	zassert_equal(can_app_rx_total(), t0 + 3, "total: 3 frames accepted");
	expect_payload(0x121, c, 2);
}

/* Req. 2: standard IDs outside 0x120..0x12B are ignored, including the
 * neighbours that share a mask filter with the range (0x12C..0x12F).
 */
ZTEST(can_bus_001, test_4_out_of_range_ids_ignored)
{
	static const uint32_t ids[] = {0x11F, 0x12C, 0x12D, 0x12E, 0x12F, 0x130,
				       0x020, 0x520, 0x7FF, 0x000, 0x1A0};
	static const uint8_t p[8] = {9, 9, 9, 9, 9, 9, 9, 9};
	uint32_t before[N_IDS];
	uint8_t buf[8];
	uint8_t len;

	snapshot(before);
	for (size_t i = 0; i < ARRAY_SIZE(ids); i++) {
		send(ids[i], 0, 8, p);
	}
	settle();
	expect_unchanged(before, "an out-of-range standard ID");
	for (size_t i = 0; i < ARRAY_SIZE(ids); i++) {
		zassert_equal(can_app_rx_count(ids[i]), 0, "0x%x was counted", ids[i]);
	}
	zassert_equal(can_app_last_payload(0x12C, buf, &len), -EINVAL);
	zassert_equal(can_app_last_payload(0x12F, buf, &len), -EINVAL);
}

/* Req. 2: extended-ID frames are ignored even with an in-range numeric ID. */
ZTEST(can_bus_001, test_5_extended_ids_ignored)
{
	static const uint8_t p[4] = {0xEE, 0xEE, 0xEE, 0xEE};
	static const uint8_t keep[2] = {0x01, 0x02};
	uint32_t before[N_IDS];

	send(0x124, 0, 2, keep);
	settle();
	snapshot(before);
	for (uint32_t id = FIRST; id <= LAST; id++) {
		send(id, CAN_FRAME_IDE, 4, p);
	}
	send(0x1FFFF124, CAN_FRAME_IDE, 4, p);
	settle();
	expect_unchanged(before, "an extended-ID frame");
	expect_payload(0x124, keep, 2);
}

/* Req. 2: remote (RTR) frames are ignored even with an in-range ID. */
ZTEST(can_bus_001, test_6_remote_frames_ignored)
{
	static const uint8_t keep[3] = {0x0A, 0x0B, 0x0C};
	uint32_t before[N_IDS];

	send(0x122, 0, 3, keep);
	settle();
	snapshot(before);
	send(0x122, CAN_FRAME_RTR, 8, NULL);
	send(0x122, CAN_FRAME_RTR, 0, NULL);
	send(0x127, CAN_FRAME_RTR, 4, NULL);
	settle();
	expect_unchanged(before, "a remote frame");
	expect_payload(0x122, keep, 3);
}

/* Req. 4: a burst of 16 back-to-back wanted frames is not lost. The suite
 * queues all 16 before it yields, so the controller delivers them one after
 * another without the processing thread running in between.
 */
ZTEST(can_bus_001, test_7_burst_of_16_not_lost)
{
	uint8_t p[8] = {0};
	uint32_t n0 = can_app_rx_count(0x123);
	uint32_t t0 = can_app_rx_total();

	for (int i = 0; i < 16; i++) {
		p[0] = (uint8_t)i;
		p[7] = (uint8_t)(0xF0 + i);
		send(0x123, 0, 8, p);
	}
	settle();
	zassert_equal(can_app_rx_count(0x123), n0 + 16, "burst: %u of 16 frames counted",
		      can_app_rx_count(0x123) - n0);
	zassert_equal(can_app_rx_total(), t0 + 16, "total: 16 frames accepted");
	expect_payload(0x123, p, 8);
}

/* Req. 1 + 2 together: mixed traffic, exact per-ID counts. */
ZTEST(can_bus_001, test_8_mixed_traffic)
{
	uint8_t p[8] = {0};
	uint32_t before[N_IDS];
	uint32_t want[N_IDS];

	snapshot(before);
	memcpy(want, before, sizeof(want));
	for (int round = 0; round < 3; round++) {
		p[0] = (uint8_t)round;
		send(0x126, 0, 1, p);                 /* wanted */
		send(0x126, CAN_FRAME_IDE, 1, p);     /* extended */
		send(0x126, CAN_FRAME_RTR, 1, NULL);  /* remote */
		send(0x12D, 0, 1, p);                 /* out of range */
		send(0x128, 0, 6, p);                 /* wanted */
		want[0x6]++;
		want[0x8]++;
		settle();
	}
	for (uint32_t i = 0; i < N_IDS; i++) {
		zassert_equal(can_app_rx_count(FIRST + i), want[i], "0x%x: count %u, want %u",
			      FIRST + i, can_app_rx_count(FIRST + i), want[i]);
	}
	zassert_equal(can_app_rx_total(), total_before + 6, "total: 6 wanted frames of 15");
	p[0] = 2;
	expect_payload(0x126, p, 1);
	expect_payload(0x128, p, 6);
}

ZTEST_SUITE(can_bus_001, NULL, setup, NULL, NULL, NULL);
