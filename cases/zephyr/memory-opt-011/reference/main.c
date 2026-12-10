#include <zephyr/kernel.h>

#define NUM_CHANNELS    4
#define SAMPLE_DEPTH    4   /* samples per channel in one block read */
#define FILTER_WINDOW   8   /* moving-average length, in samples */
#define OUTPUT_BUF_SIZE NUM_CHANNELS
#define NUM_PASSES      5
#define PASS_PERIOD_MS  100

/* One block read: SAMPLE_DEPTH samples for each channel */
static uint16_t raw_samples[NUM_CHANNELS * SAMPLE_DEPTH];
/*
 * Filter state carried across passes: the last FILTER_WINDOW samples of
 * each channel, as a ring written at filter_head.
 */
static uint32_t filter_state[NUM_CHANNELS * FILTER_WINDOW];
static uint32_t filter_head;
static uint32_t filter_fill;
/* Averages ready for transmission */
static uint16_t output_buf[OUTPUT_BUF_SIZE];

/* Simulate a block read: a ramp per channel that moves on every pass */
static void read_sensors(uint32_t pass)
{
    for (int ch = 0; ch < NUM_CHANNELS; ch++) {
        for (int s = 0; s < SAMPLE_DEPTH; s++) {
            raw_samples[ch * SAMPLE_DEPTH + s] =
                (uint16_t)(ch * 100 + pass * SAMPLE_DEPTH + s);
        }
    }
}

/* Push every new sample into its channel's history ring */
static void update_filter(void)
{
    for (int s = 0; s < SAMPLE_DEPTH; s++) {
        for (int ch = 0; ch < NUM_CHANNELS; ch++) {
            filter_state[ch * FILTER_WINDOW + filter_head] =
                raw_samples[ch * SAMPLE_DEPTH + s];
        }
        filter_head = (filter_head + 1) % FILTER_WINDOW;
        if (filter_fill < FILTER_WINDOW) {
            filter_fill++;
        }
    }
}

/* Average each channel's history into the output buffer */
static void compute_output(void)
{
    for (int ch = 0; ch < NUM_CHANNELS; ch++) {
        uint32_t sum = 0;

        /* Slots not yet filled are still 0, so dividing by the fill works */
        for (int w = 0; w < FILTER_WINDOW; w++) {
            sum += filter_state[ch * FILTER_WINDOW + w];
        }
        output_buf[ch] = (uint16_t)(sum / filter_fill);
    }
}

int main(void)
{
    printk("Sensor pipeline started (RAM budget: 32KB target)\n");

    for (uint32_t pass = 0; pass < NUM_PASSES; pass++) {
        read_sensors(pass);
        update_filter();
        compute_output();

        for (int ch = 0; ch < NUM_CHANNELS; ch++) {
            printk("Pass %u ch%d avg: %u\n", pass, ch, output_buf[ch]);
        }

        k_msleep(PASS_PERIOD_MS);
    }

    printk("Pipeline complete\n");
    return 0;
}
