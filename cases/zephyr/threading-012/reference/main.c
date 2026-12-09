#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <zephyr/sys/atomic.h>
#include <stdbool.h>

#define SENSOR_PERIOD_MS   100
#define OUTPUT_PERIOD_MS   1000
#define FILTER_LEN         10
#define SENSOR_STACK_SIZE  1024
#define OUTPUT_STACK_SIZE  1024
#define SENSOR_PRIORITY    5
#define OUTPUT_PRIORITY    7

/* Message queue: sensor thread produces, output thread consumes */
K_MSGQ_DEFINE(filtered_msgq, sizeof(int32_t), 4, 4);

/* Samples lost because the queue could not take them */
static atomic_t dropped_samples = ATOMIC_INIT(0);

/* Circular buffer for moving average */
static int32_t samples[FILTER_LEN];
static int     sample_idx;
static int32_t sample_sum;
static int     sample_count;

/* Simulated sensor read */
static int32_t read_sensor(void)
{
    static int32_t value = 100;
    /* Simple ramp simulation */
    value = (value + 3) % 1024;
    return value;
}

static int32_t moving_average(int32_t new_sample)
{
    /* Remove oldest sample from sum when buffer is full */
    if (sample_count == FILTER_LEN) {
        sample_sum -= samples[sample_idx];
    } else {
        sample_count++;
    }

    samples[sample_idx] = new_sample;
    sample_sum += new_sample;
    sample_idx = (sample_idx + 1) % FILTER_LEN;

    return sample_sum / sample_count;
}

static void sensor_thread(void *p1, void *p2, void *p3)
{
    ARG_UNUSED(p1);
    ARG_UNUSED(p2);
    ARG_UNUSED(p3);

    while (1) {
        int32_t raw = read_sensor();
        int32_t filtered = moving_average(raw);

        /* Non-blocking put; if the queue is full, discard the oldest
         * sample so the newest one is kept.
         */
        if (k_msgq_put(&filtered_msgq, &filtered, K_NO_WAIT) != 0) {
            int32_t stale;

            (void)k_msgq_get(&filtered_msgq, &stale, K_NO_WAIT);
            if (k_msgq_put(&filtered_msgq, &filtered, K_NO_WAIT) != 0) {
                atomic_inc(&dropped_samples);
            }
        }

        k_sleep(K_MSEC(SENSOR_PERIOD_MS));
    }
}

static void output_thread(void *p1, void *p2, void *p3)
{
    ARG_UNUSED(p1);
    ARG_UNUSED(p2);
    ARG_UNUSED(p3);

    while (1) {
        int32_t value;
        int32_t latest = 0;
        bool have_sample = false;

        /* Drain the queue and keep only the newest filtered sample */
        while (k_msgq_get(&filtered_msgq, &value, K_NO_WAIT) == 0) {
            latest = value;
            have_sample = true;
        }

        if (have_sample) {
            printk("filtered=%d\n", latest);
        } else {
            printk("filtered: no data\n");
        }

        atomic_val_t dropped = atomic_clear(&dropped_samples);

        if (dropped != 0) {
            printk("warning: %ld samples dropped\n", (long)dropped);
        }

        k_sleep(K_SECONDS(1));
    }
}

K_THREAD_DEFINE(sensor_tid, SENSOR_STACK_SIZE,
                sensor_thread, NULL, NULL, NULL,
                SENSOR_PRIORITY, 0, 0);

K_THREAD_DEFINE(output_tid, OUTPUT_STACK_SIZE,
                output_thread, NULL, NULL, NULL,
                OUTPUT_PRIORITY, 0, 0);

int main(void)
{
    printk("Sensor-filter-UART pipeline started\n");
    k_sleep(K_FOREVER);
    return 0;
}
