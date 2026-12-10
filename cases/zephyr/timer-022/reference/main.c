/*
 * link_supervisor.c - supervise the serial links to the expansion modules.
 *
 * Each of the NUM_LINKS expansion modules sends a status frame at least every
 * 500 ms. The frame parser calls link_rx_seen() for every valid frame. A link
 * that has received no frame for more than LINK_TIMEOUT_MS is reported lost
 * (once), and reported up again when the next frame arrives. Every
 * HEARTBEAT_MS a heartbeat is broadcast to all modules; a module that misses
 * heartbeats for 3 s drops into its fail-safe state.
 *
 * link_poll() is called from the main loop every 10 ms.
 *
 * Time base: board_millis() returns the 32-bit millisecond counter of the RTC
 * peripheral. It counts from power-on and is never reset.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <stdbool.h>
#include <stdint.h>

/* Platform (board support package, not in this file). */
uint32_t board_millis(void);
void link_report(int ch, bool up); /* log + front-panel LED */
void heartbeat_send(void);         /* broadcast one heartbeat frame */

#define NUM_LINKS 4
#define LINK_TIMEOUT_MS 3000u
#define HEARTBEAT_MS 1000u
#define POLL_MS 10

struct link {
	uint32_t last_rx; /* board_millis() of the last valid frame */
	bool up;
};

static struct link links[NUM_LINKS];
static uint32_t next_heartbeat;

void link_init(void)
{
	uint32_t now = board_millis();

	for (int ch = 0; ch < NUM_LINKS; ch++) {
		links[ch].last_rx = now;
		links[ch].up = true;
	}
	next_heartbeat = now + HEARTBEAT_MS;
}

/* Called by the frame parser (thread context) for every valid frame. */
void link_rx_seen(int ch)
{
	if (ch < 0 || ch >= NUM_LINKS) {
		return;
	}
	links[ch].last_rx = board_millis();
	if (!links[ch].up) {
		links[ch].up = true;
		link_report(ch, true);
	}
}

void link_poll(void)
{
	uint32_t now = board_millis();

	for (int ch = 0; ch < NUM_LINKS; ch++) {
		/*
		 * Compare elapsed time, not absolute timestamps: board_millis()
		 * wraps to 0 after 2^32 ms (~49.7 days) and the unsigned
		 * difference stays correct across the wrap.
		 */
		if (links[ch].up && (uint32_t)(now - links[ch].last_rx) > LINK_TIMEOUT_MS) {
			links[ch].up = false;
			link_report(ch, false);
		}
	}

	/* keep the heartbeat on a fixed 1 s grid, independent of poll jitter */
	if ((int32_t)(now - next_heartbeat) >= 0) {
		heartbeat_send();
		next_heartbeat += HEARTBEAT_MS;
	}
}

int main(void)
{
	link_init();
	printk("link supervisor: %d links, timeout %u ms\n", NUM_LINKS, LINK_TIMEOUT_MS);
	for (;;) {
		link_poll();
		k_msleep(POLL_MS);
	}
	return 0;
}
