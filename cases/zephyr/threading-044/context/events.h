/* events.h - system event types carried by the event bus (evbus.h).
 *
 * Every event type has one fixed payload struct. Publishers fill it in a
 * buffer of their own and pass its address to evbus_publish(); see evbus.h
 * for how long that address stays valid.
 */
#ifndef EVENTS_H_
#define EVENTS_H_

#include <stdint.h>

/* Event type bits; a subscription mask is an OR of these. */
#define EV_TICK   0x0001u /* 1 kHz scheduler tick:        struct ev_tick   */
#define EV_BUTTON 0x0002u /* front-panel key:             struct ev_button */
#define EV_ALARM  0x0004u /* supervision alarm:           struct ev_alarm  */

struct ev_tick {
	uint32_t ts_ms;
};

struct ev_button {
	uint8_t key;
	uint8_t pressed;
	uint32_t ts_ms;
};

/* Raised by the supervision code, mostly from interrupt handlers
 * (over-current comparator, brown-out detector, door switch). They come in
 * bursts: one fault often trips several monitors within microseconds.
 */
struct ev_alarm {
	uint16_t code;  /* ALARM_* code */
	int32_t value;  /* value that tripped the monitor, code-specific units */
	uint32_t ts_ms; /* k_uptime_get_32() when the alarm was raised */
};

#endif /* EVENTS_H_ */
