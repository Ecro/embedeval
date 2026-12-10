/* Hidden behaviour tests for can-bus-002 (not shown to the model).
 *
 * Expected payloads were computed with an independent DBC encoder and
 * cross-checked against the cantools library (Vector DBC semantics; cantools
 * agrees on every vector without a rounding tie; its own encoder rounds ties
 * to even, so tie vectors follow the prompt's "halfway away from zero").
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <zephyr/drivers/can.h>
#include <string.h>

struct vehicle_status {
	double engine_speed;
	double coolant_temp;
	double torque;
	double gear;
	double alive_counter;
	double lat_accel;
	double wheel_speed;
};

int vehicle_status_pack(const struct vehicle_status *msg, uint8_t data[8]);
void vehicle_status_unpack(const uint8_t data[8], struct vehicle_status *msg);
int vehicle_status_send(const struct device *can, const struct vehicle_status *msg);

static const struct device *const can_dev = DEVICE_DT_GET(DT_CHOSEN(zephyr_canbus));

#define VS(es, ct, tq, g, ac, la, ws)                                                         \
	{.engine_speed = (es), .coolant_temp = (ct), .torque = (tq), .gear = (g),             \
	 .alive_counter = (ac), .lat_accel = (la), .wheel_speed = (ws)}

static void hex(char *out, const uint8_t *d)
{
	static const char digits[] = "0123456789abcdef";

	for (int i = 0; i < 8; i++) {
		out[3 * i] = digits[d[i] >> 4];
		out[3 * i + 1] = digits[d[i] & 0xF];
		out[3 * i + 2] = (i == 7) ? '\0' : ' ';
	}
}

static int pack_expect(const char *name, const struct vehicle_status *v, const uint8_t want[8],
		       uint8_t prefill)
{
	uint8_t got[8];
	char g[24], w[24];
	int ret;

	memset(got, prefill, sizeof(got));
	ret = vehicle_status_pack(v, got);
	hex(g, got);
	hex(w, want);
	zassert_mem_equal(got, want, 8, "%s: packed [%s], want [%s]", name, g, w);
	return ret;
}

/* DBC layout: Motorola EngineSpeed/Torque, Intel others; plain in-range values. */
ZTEST(can_bus_002, test_01_pack_positive_values)
{
	const struct vehicle_status v = VS(1234.5, 90, 250.0, 3, 5, 1.5, 88.5);
	const uint8_t want[8] = {0x13, 0x4a, 0x82, 0x31, 0xf4, 0xb5, 0x44, 0x2c};

	zassert_equal(pack_expect("v1", &v, want, 0x00), 0, "nothing was clamped");
}

/* Signed signals (two's complement), Motorola Torque crossing bytes 3-4. */
ZTEST(can_bus_002, test_02_pack_negative_signed_values)
{
	const struct vehicle_status a = VS(800.25, -25, -250.5, 0, 15, -3.0, 0.5);
	const uint8_t wa[8] = {0x0c, 0x81, 0x0f, 0x0e, 0x0b, 0xaf, 0x76, 0x00};
	const struct vehicle_status b = VS(6000, 0, -1.0, 7, 9, -0.02, 255.5);
	const uint8_t wb[8] = {0x5d, 0xc0, 0x28, 0x7f, 0xfe, 0xf9, 0xff, 0x7f};

	zassert_equal(pack_expect("negative", &a, wa, 0x00), 0, "nothing was clamped");
	zassert_equal(pack_expect("minus-one-lsb", &b, wb, 0x00), 0, "nothing was clamped");
}

/* [min|max] limits themselves are in range: encoded exactly, not clamped. */
ZTEST(can_bus_002, test_03_pack_exact_limits_not_clamped)
{
	const struct vehicle_status hi = VS(16383.75, 215, 1023.5, 8, 10, 10.22, 500);
	const uint8_t whi[8] = {0xff, 0xff, 0xff, 0x87, 0xff, 0xfa, 0x1f, 0xfa};
	const struct vehicle_status lo = VS(0, -40, -1024, 0, 0, -10.24, 0);
	const uint8_t wlo[8] = {0x00, 0x00, 0x00, 0x08, 0x00, 0x00, 0x20, 0x00};

	zassert_equal(pack_expect("max", &hi, whi, 0x00), 0, "values at max are not clamped");
	zassert_equal(pack_expect("min", &lo, wlo, 0x00), 0, "values at min are not clamped");
}

/* "halfway cases rounded away from zero" (exact binary ties only). */
ZTEST(can_bus_002, test_04_pack_rounds_half_away_from_zero)
{
	/* EngineSpeed 0.125 -> 0.5 -> 1, CoolantTemp 20.5 -> 60.5 -> 61,
	 * Torque 10.25 -> 20.5 -> 21, WheelSpeed 100.25 -> 200.5 -> 201
	 */
	const struct vehicle_status a = VS(0.125, 20.5, 10.25, 2, 1, 0.0, 100.25);
	const uint8_t wa[8] = {0x00, 0x01, 0x3d, 0x20, 0x15, 0x01, 0x40, 0x32};
	/* EngineSpeed 1000.2 -> 4000.8 -> 4001, CoolantTemp -39.5 -> 0.5 -> 1,
	 * Torque -10.25 -> -20.5 -> -21, LatAccel -1.005 -> -50.25 -> -50,
	 * WheelSpeed 0.25 -> 0.5 -> 1
	 */
	const struct vehicle_status b = VS(1000.2, -39.5, -10.25, 1, 2, -1.005, 0.25);
	const uint8_t wb[8] = {0x0f, 0xa1, 0x01, 0x1f, 0xeb, 0xe2, 0x7c, 0x00};
	/* EngineSpeed 1000.1 -> 4000.4 -> 4000, CoolantTemp 0.4 -> 40.4 -> 40,
	 * Torque -0.25 -> -0.5 -> -1 (0xFFF), LatAccel 1.005 -> 50.25 -> 50,
	 * WheelSpeed 0.75 -> 1.5 -> 2
	 */
	const struct vehicle_status c = VS(1000.1, 0.4, -0.25, 1, 3, 1.005, 0.75);
	const uint8_t wc[8] = {0x0f, 0xa0, 0x28, 0x1f, 0xff, 0x23, 0x83, 0x00};

	zassert_equal(pack_expect("ties", &a, wa, 0x00), 0);
	zassert_equal(pack_expect("negative ties", &b, wb, 0x00), 0);
	zassert_equal(pack_expect("-0.5 lsb", &c, wc, 0x00), 0);
}

/* "clamped to the nearer limit first"; return value counts clamped signals. */
ZTEST(can_bus_002, test_05_pack_clamps_to_min_max)
{
	const struct vehicle_status hi = VS(20000, 300, 5000, 12, 20, 50, 600);
	const uint8_t whi[8] = {0xff, 0xff, 0xff, 0x87, 0xff, 0xff, 0x1f, 0xfa};
	const struct vehicle_status lo = VS(-5, -100, -5000, -1, -3, -50, -1);
	const uint8_t wlo[8] = {0x00, 0x00, 0x00, 0x08, 0x00, 0x00, 0x20, 0x00};
	/* only Torque (1023.75 > 1023.5) and Gear (9 > 8) are out of range */
	const struct vehicle_status two = VS(1500, 80, 1023.75, 9, 4, 0.1, 500);
	const uint8_t wtwo[8] = {0x17, 0x70, 0x78, 0x87, 0xff, 0x54, 0x00, 0xfa};
	int n;

	n = pack_expect("all above max", &hi, whi, 0x00);
	zassert_equal(n, 7, "7 signals were clamped, pack returned %d", n);
	n = pack_expect("all below min", &lo, wlo, 0x00);
	zassert_equal(n, 7, "7 signals were clamped, pack returned %d", n);
	n = pack_expect("two out of range", &two, wtwo, 0x00);
	zassert_equal(n, 2, "2 signals were clamped, pack returned %d", n);
}

/* "Writes all 8 bytes of data; whatever data held before must not leak". */
ZTEST(can_bus_002, test_06_pack_ignores_previous_buffer)
{
	const struct vehicle_status zero = VS(0, -40, 0, 0, 0, 0, 0);
	const uint8_t wz[8] = {0};
	const struct vehicle_status v = VS(1234.5, 90, 250.0, 3, 5, 1.5, 88.5);
	const uint8_t wv[8] = {0x13, 0x4a, 0x82, 0x31, 0xf4, 0xb5, 0x44, 0x2c};

	pack_expect("zero over 0xFF", &zero, wz, 0xFF);
	pack_expect("zero over 0x5A", &zero, wz, 0x5A);
	pack_expect("v1 over 0xFF", &v, wv, 0xFF);
	pack_expect("v1 over 0xA5", &v, wv, 0xA5);
}

#define EPS 1e-6

static void expect_decoded(const char *name, const uint8_t d[8], const struct vehicle_status *w)
{
	struct vehicle_status g;

	memset(&g, 0, sizeof(g));
	vehicle_status_unpack(d, &g);
	zassert_within(g.engine_speed, w->engine_speed, EPS, "%s: EngineSpeed %.4f want %.4f",
		       name, g.engine_speed, w->engine_speed);
	zassert_within(g.coolant_temp, w->coolant_temp, EPS, "%s: CoolantTemp %.4f want %.4f",
		       name, g.coolant_temp, w->coolant_temp);
	zassert_within(g.torque, w->torque, EPS, "%s: Torque %.4f want %.4f", name, g.torque,
		       w->torque);
	zassert_within(g.gear, w->gear, EPS, "%s: Gear %.4f want %.4f", name, g.gear, w->gear);
	zassert_within(g.alive_counter, w->alive_counter, EPS, "%s: AliveCounter %.4f want %.4f",
		       name, g.alive_counter, w->alive_counter);
	zassert_within(g.lat_accel, w->lat_accel, EPS, "%s: LatAccel %.4f want %.4f", name,
		       g.lat_accel, w->lat_accel);
	zassert_within(g.wheel_speed, w->wheel_speed, EPS, "%s: WheelSpeed %.4f want %.4f", name,
		       g.wheel_speed, w->wheel_speed);
}

/* physical = raw * factor + offset, signed signals sign-extended. */
ZTEST(can_bus_002, test_07_unpack_known_payloads)
{
	const uint8_t d1[8] = {0x13, 0x4a, 0x82, 0x31, 0xf4, 0xb5, 0x44, 0x2c};
	const struct vehicle_status w1 = VS(1234.5, 90, 250.0, 3, 5, 1.5, 88.5);
	const uint8_t d2[8] = {0x0c, 0x81, 0x0f, 0x0e, 0x0b, 0xaf, 0x76, 0x00};
	const struct vehicle_status w2 = VS(800.25, -25, -250.5, 0, 15, -3.0, 0.5);
	const uint8_t d3[8] = {0x00, 0x00, 0x00, 0x08, 0x00, 0x00, 0x20, 0x00};
	const struct vehicle_status w3 = VS(0, -40, -1024, 0, 0, -10.24, 0);

	expect_decoded("positive", d1, &w1);
	expect_decoded("negative", d2, &w2);
	expect_decoded("minimum", d3, &w3);
}

/* "Do not clamp when decoding": raw values beyond [min|max] decode as is. */
ZTEST(can_bus_002, test_08_unpack_does_not_clamp)
{
	const uint8_t ff[8] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
	/* Gear raw 15 (> max 8), WheelSpeed raw 1023 (> max 500), Torque raw
	 * 0xFFF = -1, LatAccel raw 0x3FF = -1
	 */
	const struct vehicle_status wff = VS(16383.75, 215, -0.5, 15, 15, -0.02, 511.5);
	/* Gear raw 13, WheelSpeed raw 1010, Torque raw 0x7FF, LatAccel raw 0x1FF,
	 * EngineSpeed raw 0x8001
	 */
	const uint8_t d[8] = {0x80, 0x01, 0x00, 0xd7, 0xff, 0xf7, 0x9f, 0xfc};
	const struct vehicle_status wd = VS(8192.25, -40, 1023.5, 13, 7, 10.22, 505.0);

	expect_decoded("all ones", ff, &wff);
	expect_decoded("out of range raw", d, &wd);
}

/* Pack then unpack across each signal's whole range: error <= factor / 2. */
ZTEST(can_bus_002, test_09_round_trip_sweep)
{
	for (int i = 0; i <= 200; i++) {
		double t = i / 200.0;
		/* strictly inside every [min|max] */
		struct vehicle_status v = VS(16383.0 * t, -39.9 + 254.8 * t, -1023.9 + 2047.0 * t,
					     (double)(i % 9), (double)(i % 16),
					     -10.2 + 20.4 * (1.0 - t), 499.9 * (1.0 - t));
		struct vehicle_status g;
		uint8_t d[8];

		zassert_equal(vehicle_status_pack(&v, d), 0, "step %d: nothing is out of range",
			      i);
		vehicle_status_unpack(d, &g);
		zassert_within(g.engine_speed, v.engine_speed, 0.125 + EPS, "step %d", i);
		zassert_within(g.coolant_temp, v.coolant_temp, 0.5 + EPS, "step %d", i);
		zassert_within(g.torque, v.torque, 0.25 + EPS, "step %d", i);
		zassert_within(g.gear, v.gear, EPS, "step %d", i);
		zassert_within(g.alive_counter, v.alive_counter, EPS, "step %d", i);
		zassert_within(g.lat_accel, v.lat_accel, 0.01 + EPS, "step %d", i);
		zassert_within(g.wheel_speed, v.wheel_speed, 0.25 + EPS, "step %d", i);
	}
}

/* vehicle_status_send(): one classic data frame, id from "BO_ 416"
 * (0x1A0, standard 11-bit identifier in the DBC format), DLC 8, packed payload.
 */
K_MSGQ_DEFINE(seen, sizeof(struct can_frame), 8, 4);

static void on_frame(const struct device *dev, struct can_frame *frame, void *user_data)
{
	ARG_UNUSED(dev);
	ARG_UNUSED(user_data);
	(void)k_msgq_put(&seen, frame, K_NO_WAIT);
}

ZTEST(can_bus_002, test_10_send_frame_on_bus)
{
	const struct vehicle_status v = VS(800.25, -25, -250.5, 0, 15, -3.0, 0.5);
	const uint8_t want[8] = {0x0c, 0x81, 0x0f, 0x0e, 0x0b, 0xaf, 0x76, 0x00};
	/* listen to everything, standard and extended */
	const struct can_filter all_std = {.id = 0, .mask = 0, .flags = 0};
	const struct can_filter all_ext = {.id = 0, .mask = 0, .flags = CAN_FILTER_IDE};
	struct can_frame f;
	int f1, f2;

	k_msgq_purge(&seen);
	f1 = can_add_rx_filter(can_dev, on_frame, NULL, &all_std);
	f2 = can_add_rx_filter(can_dev, on_frame, NULL, &all_ext);
	zassert_true(f1 >= 0 && f2 >= 0, "suite could not install its filters");

	zassert_equal(vehicle_status_send(can_dev, &v), 0, "send failed");
	zassert_ok(k_msgq_get(&seen, &f, K_MSEC(500)), "no frame on the bus");
	zassert_equal(f.flags & (CAN_FRAME_IDE | CAN_FRAME_RTR | CAN_FRAME_FDF), 0,
		      "must be a classic data frame with a standard identifier (flags 0x%x)",
		      f.flags);
	zassert_equal(f.id, 0x1A0, "identifier 0x%x, want 0x1A0 (BO_ 416)", f.id);
	zassert_equal(f.dlc, 8, "DLC %u, want 8", f.dlc);
	zassert_mem_equal(f.data, want, 8, "payload differs from the packed message");
	zassert_not_equal(k_msgq_get(&seen, &f, K_MSEC(100)), 0, "more than one frame sent");

	can_remove_rx_filter(can_dev, f1);
	can_remove_rx_filter(can_dev, f2);
}

/* "Returns ... a negative error code if sending failed": the controller is
 * stopped, so the CAN driver rejects the frame.
 */
ZTEST(can_bus_002, test_11_send_reports_failure)
{
	const struct vehicle_status v = VS(1234.5, 90, 250.0, 3, 5, 1.5, 88.5);
	int ret;

	zassert_ok(can_stop(can_dev));
	ret = vehicle_status_send(can_dev, &v);
	zassert_ok(can_start(can_dev));
	zassert_true(ret < 0, "send on a stopped controller returned %d", ret);
}

static void *setup(void)
{
	zassert_true(device_is_ready(can_dev), "CAN controller not ready");
	zassert_ok(can_set_mode(can_dev, CAN_MODE_LOOPBACK));
	zassert_ok(can_start(can_dev));
	return NULL;
}

ZTEST_SUITE(can_bus_002, NULL, setup, NULL, NULL, NULL);
