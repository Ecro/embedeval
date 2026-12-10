/* Hidden behaviour tests for timer-022 (not shown to the model).
 *
 * board_millis() is the test's own 32-bit millisecond counter, so a test can
 * start the clock anywhere, including just before the 2^32 wrap the bug
 * report describes. link_report() and heartbeat_send() record what the
 * supervisor did and when. The tests call link_init(), link_rx_seen() and
 * link_poll() the way the firmware's main loop and frame parser do: a poll
 * every 10 ms, a frame from each live module every 200 ms.
 */
#include <zephyr/ztest.h>
#include <stdbool.h>
#include <stdint.h>

void link_init(void);
void link_rx_seen(int ch);
void link_poll(void);

#define NUM_LINKS 4
#define POLL_MS 10u
#define FRAME_MS 200u
#define MAX_EVENTS 64

static uint32_t now_ms;

struct report {
	int ch;
	bool up;
	uint32_t at; /* ms since the test's start */
};

static struct {
	uint32_t t0; /* board_millis() at the test's start */
	struct report reports[MAX_EVENTS];
	int n_reports;
	uint32_t hb_at[MAX_EVENTS];
	int n_hb;
} rec;

uint32_t board_millis(void)
{
	return now_ms;
}

void link_report(int ch, bool up)
{
	if (rec.n_reports < MAX_EVENTS) {
		rec.reports[rec.n_reports] = (struct report){ ch, up, now_ms - rec.t0 };
	}
	rec.n_reports++;
}

void heartbeat_send(void)
{
	if (rec.n_hb < MAX_EVENTS) {
		rec.hb_at[rec.n_hb] = now_ms - rec.t0;
	}
	rec.n_hb++;
}

static void start_at(uint32_t t)
{
	memset(&rec, 0, sizeof(rec));
	now_ms = t;
	rec.t0 = t;
	link_init();
}

/*
 * Advance the clock for duration ms: poll every 10 ms; every 200 ms each
 * module whose bit is set in alive_mask sends a frame.
 */
static void run(uint32_t duration, unsigned int alive_mask)
{
	for (uint32_t t = 0; t < duration; t += POLL_MS) {
		now_ms += POLL_MS;
		if ((now_ms - rec.t0) % FRAME_MS == 0) {
			for (int ch = 0; ch < NUM_LINKS; ch++) {
				if (alive_mask & BIT(ch)) {
					link_rx_seen(ch);
				}
			}
		}
		link_poll();
	}
}

/*
 * File header: one heartbeat every HEARTBEAT_MS (1000 ms) on a fixed grid.
 * Checks count and spacing; a poll period (10 ms) of tolerance on spacing.
 */
static void assert_heartbeats(uint32_t duration)
{
	uint32_t want = duration / 1000u;

	zassert_true(rec.n_hb >= (int)want - 1 && rec.n_hb <= (int)want + 1,
		     "%d heartbeats in %u ms, want %u (one per second)", rec.n_hb, duration,
		     want);
	for (int i = 1; i < rec.n_hb && i < MAX_EVENTS; i++) {
		uint32_t gap = rec.hb_at[i] - rec.hb_at[i - 1];

		zassert_true(gap >= 1000u - POLL_MS && gap <= 1000u + POLL_MS,
			     "heartbeats %d and %d sent %u ms apart (at +%u and +%u ms)", i - 1, i,
			     gap, rec.hb_at[i - 1], rec.hb_at[i]);
	}
}

static void assert_no_reports(void)
{
	zassert_equal(rec.n_reports, 0,
		      "%d link report(s) while every module was sending, first: link %d %s at "
		      "+%u ms",
		      rec.n_reports, rec.reports[0].ch, rec.reports[0].up ? "up" : "lost",
		      rec.reports[0].at);
}

/*
 * File header: a link is reported lost once when no frame came for more than
 * LINK_TIMEOUT_MS (3000 ms). Polls run every 10 ms, so the report is due at
 * an elapsed time of 3000 or 3010 ms after the last frame (either reading of
 * "more than" at poll granularity), never before.
 */
static void assert_single_loss(int ch, uint32_t last_frame_at)
{
	zassert_equal(rec.n_reports, 1, "%d link reports, want exactly one (link %d lost)",
		      rec.n_reports, ch);
	zassert_equal(rec.reports[0].ch, ch, "link %d reported, want link %d",
		      rec.reports[0].ch, ch);
	zassert_false(rec.reports[0].up, "link %d reported up, want lost", ch);

	uint32_t elapsed = rec.reports[0].at - last_frame_at;

	zassert_true(elapsed >= 3000u && elapsed <= 3000u + POLL_MS,
		     "link %d reported lost %u ms after its last frame (timeout is 3000 ms)", ch,
		     elapsed);
}

/* No regression, early in the uptime: steady traffic, 1 s heartbeats. */
ZTEST(link_supervisor, test_steady_traffic_early_uptime)
{
	start_at(5000u);
	run(20000u, 0xF);
	assert_no_reports();
	assert_heartbeats(20000u);
}

/* No regression: a module that stops is reported lost once, then up again. */
ZTEST(link_supervisor, test_loss_and_recovery_early_uptime)
{
	start_at(123456u);
	run(2000u, 0xF);
	uint32_t last = 2000u;

	run(6000u, 0xF & ~BIT(2));
	assert_single_loss(2, last);

	run(1000u, 0xF);
	zassert_equal(rec.n_reports, 2, "%d reports, want lost then up", rec.n_reports);
	zassert_equal(rec.reports[1].ch, 2, "recovery reported for link %d", rec.reports[1].ch);
	zassert_true(rec.reports[1].up, "second report for link 2 is not 'up'");
}

/*
 * Bug report: at ~49.7 days of uptime (board_millis() wrapping) links were
 * reported lost although frames kept arriving, and heartbeats came in a burst
 * followed by a long silence.
 */
ZTEST(link_supervisor, test_steady_traffic_across_wrap)
{
	start_at(0xFFFFFFFFu - 7005u);
	run(20000u, 0xF);
	assert_no_reports();
	assert_heartbeats(20000u);
}

/* Same, with the clock crossing the wrap at a different phase. */
ZTEST(link_supervisor, test_steady_traffic_across_wrap_other_phase)
{
	start_at(0xFFFFFFFFu - 1504u);
	run(15000u, 0xF);
	assert_no_reports();
	assert_heartbeats(15000u);
}

/* A module that really dies shortly before the wrap must still be reported. */
ZTEST(link_supervisor, test_loss_detected_across_wrap)
{
	start_at(0xFFFFFFFFu - 6000u);
	run(4000u, 0xF);
	uint32_t last = 4000u; /* last frame from link 1 ~2000 ms before the wrap */

	run(8000u, 0xF & ~BIT(1));
	assert_single_loss(1, last);
}

/* A module that dies within the timeout of the wrap (deadline past 2^32). */
ZTEST(link_supervisor, test_loss_with_deadline_past_wrap)
{
	start_at(0xFFFFFFFFu - 2000u);
	run(800u, 0xF);
	uint32_t last = 800u; /* last frame from link 3 ~1200 ms before the wrap */

	run(8000u, 0xF & ~BIT(3));
	assert_single_loss(3, last);
}

/*
 * File header ("never reset", same behaviour at every uptime): the middle of
 * the counter range (2^31, ~24.9 days) is not special either.
 */
ZTEST(link_supervisor, test_half_range_uptime)
{
	start_at(0x80000000u - 4005u);
	run(12000u, 0xF);
	assert_no_reports();
	assert_heartbeats(12000u);

	start_at(0x80000000u - 5000u);
	run(3000u, 0xF);
	uint32_t last = 3000u;

	run(8000u, 0xF & ~BIT(0));
	assert_single_loss(0, last);
}

ZTEST_SUITE(link_supervisor, NULL, NULL, NULL, NULL, NULL);
