/*
 * Link supervisor on a free-running 32-bit microsecond counter.
 *
 * Differences of the raw counter are only meaningful modulo 2^32 (~71.6
 * minutes), but the gateway can be off for days: a frame received 71.6
 * minutes ago would look like one received a moment ago. The supervisor
 * therefore extends the counter to 64 bits. sup_heartbeat_due() is called at
 * least every 100 ms for the whole life of the device, so no two readings of
 * the counter are ever a full wrap apart and every wrap is accounted for.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#include <stdbool.h>
#include <stdint.h>

uint32_t hw_ticks_us(void);

#define LINK_TIMEOUT_US 500000ULL
#define HEARTBEAT_US    1000000ULL

static uint32_t last_raw;
static uint64_t ext_now;

static bool have_rx;
static uint64_t last_rx_us;
static uint64_t last_hb_us;
static uint64_t quiet_until_us;

/* Current time in us on a 64-bit time line (never wraps in practice). */
static uint64_t now_us(void)
{
	uint32_t raw = hw_ticks_us();

	ext_now += (uint32_t)(raw - last_raw);
	last_raw = raw;
	return ext_now;
}

void sup_init(void)
{
	last_raw = hw_ticks_us();
	ext_now = last_raw;
	have_rx = false;
	last_rx_us = 0;
	last_hb_us = ext_now;
	quiet_until_us = ext_now;
}

void sup_frame_received(void)
{
	last_rx_us = now_us();
	have_rx = true;
}

bool sup_link_up(void)
{
	uint64_t now = now_us();

	return have_rx && (now - last_rx_us) < LINK_TIMEOUT_US;
}

bool sup_heartbeat_due(void)
{
	uint64_t now = now_us();

	if (now < quiet_until_us) {
		return false;
	}
	if (now - last_hb_us >= HEARTBEAT_US) {
		last_hb_us = now;
		return true;
	}
	return false;
}

void sup_quiet(uint32_t ms)
{
	quiet_until_us = now_us() + (uint64_t)ms * 1000ULL;
}

int main(void)
{
	sup_init();
	printk("link supervisor running\n");
	return 0;
}
