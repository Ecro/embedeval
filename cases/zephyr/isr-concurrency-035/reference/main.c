/*
 * 20 kHz ADC samples from an ISR to a processing thread.
 *
 * Single-producer/single-consumer ring of 1024 32-bit entries (4 KB, ~51 ms
 * of samples: more than the 20 ms hold-off plus the thread's own latency).
 * An entry is either a sample or a gap marker carrying the number of samples
 * dropped at that point. While the ring is full the ISR only counts the
 * samples it drops; the first sample it can store afterwards is preceded by
 * a marker, so the gap is reported exactly where the samples are missing,
 * however the thread's draining interleaves with the ISR.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/atomic.h>

#include <stdbool.h>
#include <stdint.h>

void dsp_push(const uint16_t *samples, size_t n);
void dsp_gap(uint32_t lost);

#define RING_LEN   1024u /* power of two */
#define GAP_FLAG   0x80000000u
#define BATCH      64u

static uint32_t ring[RING_LEN];
static atomic_t head; /* written by the ISR only */
static atomic_t tail; /* written by the thread only */
static uint32_t pending_lost; /* ISR only */

K_SEM_DEFINE(data_sem, 0, 1);

static inline uint32_t ring_used(uint32_t h, uint32_t t)
{
	return h - t;
}

void adc_sample_isr(uint16_t sample)
{
	uint32_t h = (uint32_t)atomic_get(&head);
	uint32_t t = (uint32_t)atomic_get(&tail);
	uint32_t free_slots = RING_LEN - ring_used(h, t);
	uint32_t need = (pending_lost != 0u) ? 2u : 1u;

	if (free_slots < need) {
		pending_lost++;
		return;
	}
	if (pending_lost != 0u) {
		ring[h % RING_LEN] = GAP_FLAG | pending_lost;
		h++;
		pending_lost = 0u;
	}
	ring[h % RING_LEN] = sample;
	h++;
	atomic_set(&head, (atomic_val_t)h);
	k_sem_give(&data_sem);
}

static void acq_thread(void *a, void *b, void *c)
{
	uint16_t batch[BATCH];

	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);

	for (;;) {
		k_sem_take(&data_sem, K_FOREVER);

		for (;;) {
			uint32_t t = (uint32_t)atomic_get(&tail);
			uint32_t h = (uint32_t)atomic_get(&head);
			size_t n = 0;
			uint32_t gap = 0;

			if (t == h) {
				break;
			}
			while (t != h && n < BATCH) {
				uint32_t e = ring[t % RING_LEN];

				if (e & GAP_FLAG) {
					if (n == 0u) {
						gap = e & ~GAP_FLAG;
						t++;
					}
					break;
				}
				batch[n++] = (uint16_t)e;
				t++;
			}
			/* free the slots before the (slow) processing */
			atomic_set(&tail, (atomic_val_t)t);
			if (gap != 0u) {
				dsp_gap(gap);
			}
			if (n != 0u) {
				dsp_push(batch, n);
			}
		}
	}
}

K_THREAD_STACK_DEFINE(acq_stack, 1024);
static struct k_thread acq_tcb;

void acq_init(void)
{
	atomic_set(&head, 0);
	atomic_set(&tail, 0);
	pending_lost = 0u;
	k_thread_create(&acq_tcb, acq_stack, K_THREAD_STACK_SIZEOF(acq_stack), acq_thread, NULL,
			NULL, NULL, K_PRIO_PREEMPT(10), 0, K_NO_WAIT);
}
