/*
 * accel_stream.c - stream accelerometer samples to the application.
 *
 * The accelerometer samples at 1 kHz into its 32-entry hardware FIFO and
 * drives its INT1 pin high while the FIFO holds at least WATERMARK samples
 * (INT1 goes low again as soon as the level drops below WATERMARK). INT1 is
 * wired to a GPIO configured for rising-edge interrupts: the MCU gets one
 * interrupt each time INT1 goes from low to high, nothing while it stays
 * high. When the FIFO is full, new samples are discarded by the sensor.
 *
 * The ISR only wakes the reader thread; the reader pops the samples over
 * SPI (~100 us each, longer when the bus is shared with the flash logger),
 * converts them to milli-g and hands them to accel_publish() in order.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <errno.h>
#include <stdint.h>

struct accel_raw {
	int16_t x, y, z; /* 12-bit samples, left-justified */
};

struct accel_mg {
	int32_t x, y, z; /* milli-g */
	uint32_t seq;    /* running number of published samples */
};

/* Board support package (implemented by the platform, not in this file). */
int accel_fifo_level(void);                 /* samples currently in the FIFO */
int accel_fifo_pop(struct accel_raw *out);  /* oldest sample; -ENODATA if empty */
void accel_set_watermark(int samples);
void accel_int1_enable(void);               /* rising-edge GPIO interrupt on INT1 */
void accel_publish(const struct accel_mg *s);

#define WATERMARK 8
#define MG_PER_DIGIT 2 /* +-4 g range, 12-bit */

#define READER_STACK 1024
#define READER_PRIO 5

static K_SEM_DEFINE(int1_sem, 0, 1);
static uint32_t published;
static uint32_t pop_errors;

/* Called by the GPIO driver in interrupt context on each rising edge of INT1. */
void accel_int1_isr(void)
{
	k_sem_give(&int1_sem);
}

static int32_t to_mg(int16_t raw)
{
	return (int32_t)(raw >> 4) * MG_PER_DIGIT;
}

static void publish_raw(const struct accel_raw *raw)
{
	struct accel_mg s = {
		.x = to_mg(raw->x),
		.y = to_mg(raw->y),
		.z = to_mg(raw->z),
		.seq = published,
	};

	accel_publish(&s);
	published++;
}

static void reader(void *p1, void *p2, void *p3)
{
	struct accel_raw raw;

	ARG_UNUSED(p1);
	ARG_UNUSED(p2);
	ARG_UNUSED(p3);

	for (;;) {
		k_sem_take(&int1_sem, K_FOREVER);

		/*
		 * INT1 is edge-triggered: if the FIFO is still at or above the
		 * watermark when we stop reading, INT1 never goes low and no
		 * further edge (and no further wake-up) will come. Keep reading
		 * until the level is below the watermark; any later crossing
		 * then produces a fresh rising edge.
		 */
		int n;

		while ((n = accel_fifo_level()) >= WATERMARK) {
			for (int i = 0; i < n; i++) {
				if (accel_fifo_pop(&raw) != 0) {
					pop_errors++;
					break;
				}
				publish_raw(&raw);
			}
		}
	}
}

K_THREAD_DEFINE(accel_reader, READER_STACK, reader, NULL, NULL, NULL, READER_PRIO, 0, 0);

int main(void)
{
	accel_set_watermark(WATERMARK);
	accel_int1_enable();
	printk("accel stream: watermark %d, 1 kHz\n", WATERMARK);
	return 0;
}
