/* Hidden behaviour tests for timer-034 (not shown to the model).
 *
 * hw_ticks_us() returns a counter the test advances by hand, so whole
 * wraps (2^32 us, ~71.6 min) take no wall-clock time. The main loop is
 * simulated by calling sup_heartbeat_due() at a fixed step that is never a
 * divisor of the 500/1000 ms limits, so no assertion depends on whether a
 * limit is read as "<" or "<=".
 */
#include <zephyr/ztest.h>

#include <stdbool.h>
#include <stdint.h>

void sup_init(void);
void sup_frame_received(void);
bool sup_link_up(void);
bool sup_heartbeat_due(void);
void sup_quiet(uint32_t ms);

static uint32_t counter;

uint32_t hw_ticks_us(void)
{
	return counter;
}

#define MS          1000u
#define STEP_US     (70u * MS) /* main-loop period used by the tests (<= 100 ms) */
#define WRAP        4294967296ULL

/* "the main loop calls it at least every 100 ms": one loop iteration. */
static bool loop_step(uint32_t step_us)
{
	counter += step_us;
	return sup_heartbeat_due();
}

static void boot_at(uint32_t value)
{
	counter = value;
	sup_init();
}

/* Run the main loop for `dur_us`; check every heartbeat interval lies in
 * [1000 ms, 1000 ms + one step] ("at least 1000 ms have passed since it last
 * returned true"; the loop gives it a chance every step).
 */
static void run_heartbeats(uint64_t dur_us, uint64_t *t, uint64_t *last_hb, const char *what)
{
	uint64_t end = *t + dur_us;

	while (*t < end) {
		*t += STEP_US;
		if (loop_step(STEP_US)) {
			uint64_t gap = *t - *last_hb;

			zassert_true(gap >= 1000u * MS && gap <= 1000u * MS + STEP_US,
				     "%s: heartbeat %llu ms after the previous one (counter "
				     "0x%08x)",
				     what, (unsigned long long)(gap / MS), counter);
			*last_hb = *t;
		}
	}
}

/* Function: no frame since boot -> link down, whatever the counter held at
 * boot ("can hold any value then"); 500 ms timeout; first heartbeat 1000 ms
 * after sup_init().
 */
ZTEST(supervisor, test_1_after_boot)
{
	static const uint32_t boots[] = {0u, 0x00001000u, 0x0007A000u, 0x80000000u,
					 0xFFFFF000u};

	for (size_t i = 0; i < ARRAY_SIZE(boots); i++) {
		uint64_t t = 0;
		uint64_t last_hb = 0;

		boot_at(boots[i]);
		zassert_false(sup_link_up(), "boot at 0x%08x: link up before any frame",
			      boots[i]);
		for (int k = 0; k < 5; k++) {
			bool hb = loop_step(STEP_US);

			t += STEP_US;
			zassert_false(sup_link_up(), "boot at 0x%08x: link up %u ms after boot, "
				      "no frame received", boots[i], (unsigned)(t / MS));
			zassert_false(hb, "boot at 0x%08x: heartbeat %u ms after boot", boots[i],
				      (unsigned)(t / MS));
		}
		run_heartbeats(5000u * MS, &t, &last_hb, "after boot");

		sup_frame_received();
		zassert_true(sup_link_up(), "link down right after a frame");
		loop_step(STEP_US * 6); /* 420 ms */
		zassert_true(sup_link_up(), "link down 420 ms after a frame");
		loop_step(STEP_US * 2); /* 560 ms */
		zassert_false(sup_link_up(), "link up 560 ms after the last frame");
	}
}

/* Condition: the counter wraps (every ~71.6 min, "installed for years").
 * Frames and timeouts straddling the wrap.
 */
ZTEST(supervisor, test_2_link_timeout_across_wrap)
{
	static const uint32_t rx_at[] = {0xFFFFFFFFu, 0xFFFFFF00u, 0xFFFE0000u, 0xFFF9A000u,
					 0xFFF85EE0u};

	for (size_t i = 0; i < ARRAY_SIZE(rx_at); i++) {
		boot_at(rx_at[i] - 3000u * MS);
		for (int k = 0; k < 42; k++) {
			loop_step(STEP_US); /* 2940 ms */
		}
		counter = rx_at[i];
		sup_frame_received();
		for (uint32_t dt = 10u * MS; dt < 500u * MS; dt += 30u * MS) {
			counter = rx_at[i] + dt;
			sup_heartbeat_due();
			zassert_true(sup_link_up(), "frame at 0x%08x: link down %u ms later",
				     rx_at[i], dt / MS);
		}
		for (uint32_t dt = 510u * MS; dt < 3000u * MS; dt += 50u * MS) {
			counter = rx_at[i] + dt;
			sup_heartbeat_due();
			zassert_false(sup_link_up(), "frame at 0x%08x: link up %u ms later",
				      rx_at[i], dt / MS);
		}
	}
}

/* Condition: "installed for years": frames every 200 ms keep the link up
 * through several wraps, and heartbeats keep their 1 s pace across wraps.
 */
ZTEST(supervisor, test_3_steady_operation_across_wraps)
{
	uint64_t t = 0;
	uint64_t last_hb = 0;
	uint64_t next_rx = 0;

	boot_at(0xFFFFF000u - 7000u * MS);
	while (t < 3u * WRAP + 10u * 1000u * MS) {
		t += STEP_US;
		counter += STEP_US;
		if (t >= next_rx) {
			sup_frame_received();
			next_rx = t + 200u * MS;
		}
		if (sup_heartbeat_due()) {
			uint64_t gap = t - last_hb;

			zassert_true(gap >= 1000u * MS && gap <= 1000u * MS + STEP_US,
				     "heartbeat %llu ms after the previous one (counter 0x%08x)",
				     (unsigned long long)(gap / MS), counter);
			last_hb = t;
		}
		if (t > 200u * MS) {
			zassert_true(sup_link_up(),
				     "link reported down with frames every 200 ms (counter "
				     "0x%08x)",
				     counter);
		}
	}
}

/* Condition: "The gateway can be switched off for hours or days". After the
 * last frame the link must stay down for the whole outage, including the
 * moments when the counter has advanced by a whole number of wraps since the
 * last frame (where a 32-bit difference reads as "just received").
 */
ZTEST(supervisor, test_4_outage_longer_than_a_wrap)
{
	static const uint32_t starts[] = {0x12345678u, 0xFFFFFF00u};

	for (size_t i = 0; i < ARRAY_SIZE(starts); i++) {
		uint64_t t = 0;
		uint64_t last_hb = 0;
		uint64_t rx_t;

		boot_at(starts[i]);
		run_heartbeats(2000u * MS, &t, &last_hb, "before outage");
		sup_frame_received();
		rx_t = t;
		zassert_true(sup_link_up());

		/* the gateway is off for ~3 wraps (3.6 hours); the 70 ms loop steps
		 * land several times in each 500 ms window just after a whole
		 * number of wraps since the frame
		 */
		while (t - rx_t < 3u * WRAP + 2000u * MS) {
			t += STEP_US;
			if (loop_step(STEP_US)) {
				last_hb = t;
			}
			uint64_t since = t - rx_t;

			if (since >= 510u * MS) {
				zassert_false(sup_link_up(),
					      "no frame for %llu s, but link reported up "
					      "(counter 0x%08x)",
					      (unsigned long long)(since / 1000000u), counter);
			}
		}

		/* the gateway comes back */
		sup_frame_received();
		zassert_true(sup_link_up(), "link down right after the gateway came back");
		loop_step(STEP_US);
		zassert_true(sup_link_up(), "link down 70 ms after a frame");
	}
}

/* Function: quiet periods, also when their end lies beyond a counter wrap. */
ZTEST(supervisor, test_5_quiet_period_across_wrap)
{
	static const uint32_t quiet_ms[] = {3000u, 600000u, 12345u};
	static const uint32_t start_at[] = {0xFFFFFFFFu - 1500u * MS, 0xFFFFFFFFu - 300000u * MS,
					    0x7FFFFFFFu - 2000u * MS};

	for (size_t i = 0; i < ARRAY_SIZE(quiet_ms); i++) {
		uint64_t t = 0;
		uint64_t last_hb = 0;
		uint64_t q_t;
		bool seen = false;

		boot_at(start_at[i] - 4000u * MS);
		run_heartbeats(4000u * MS, &t, &last_hb, "before quiet");
		sup_quiet(quiet_ms[i]);
		q_t = t;

		while (t - q_t < (uint64_t)quiet_ms[i] * MS + 2000u * MS) {
			t += STEP_US;
			if (loop_step(STEP_US)) {
				uint64_t since = t - q_t;

				zassert_true(since >= (uint64_t)quiet_ms[i] * MS,
					     "heartbeat %llu ms into a %u ms quiet period (counter "
					     "0x%08x)",
					     (unsigned long long)(since / MS), quiet_ms[i], counter);
				/* the last heartbeat was > 1000 ms ago, so the first one
				 * is due as soon as the quiet period is over
				 */
				zassert_true(since <= (uint64_t)quiet_ms[i] * MS + STEP_US,
					     "first heartbeat %llu ms after a %u ms quiet period",
					     (unsigned long long)(since / MS - quiet_ms[i]),
					     quiet_ms[i]);
				seen = true;
				break;
			}
		}
		zassert_true(seen, "no heartbeat after a %u ms quiet period", quiet_ms[i]);
	}

	/* a new quiet period replaces the one in progress (here: shortens it) */
	{
		uint64_t t = 0;
		uint64_t q_t;
		bool seen = false;

		boot_at(0xFFFFFFFFu - 500u * MS);
		for (int k = 0; k < 30; k++) {
			loop_step(STEP_US);
		}
		sup_quiet(60000u);
		loop_step(STEP_US);
		sup_quiet(2000u);
		q_t = t;
		while (t - q_t < 4000u * MS) {
			t += STEP_US;
			if (loop_step(STEP_US)) {
				uint64_t since = t - q_t;

				zassert_true(since >= 2000u * MS && since <= 2000u * MS + STEP_US,
					     "replaced quiet period: heartbeat after %llu ms",
					     (unsigned long long)(since / MS));
				seen = true;
				break;
			}
		}
		zassert_true(seen, "replaced 2 s quiet period never ended");
	}
}

ZTEST_SUITE(supervisor, NULL, NULL, NULL, NULL, NULL);
