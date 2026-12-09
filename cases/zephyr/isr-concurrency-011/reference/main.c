#include <zephyr/kernel.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/gpio/gpio_emul.h>

/* Stack overflow protection: prj.conf enables CONFIG_STACK_SENTINEL,
 * CONFIG_THREAD_STACK_INFO and CONFIG_INIT_STACKS.
 */

#define PROC_STACK_SIZE  1024
#define PROC_PRIORITY    5
#define RING_BUF_SIZE    16
#define NUM_CYCLES       5

/* ADC data-ready line: pin 0 of the emulated GPIO controller (native_sim) */
#define DRDY_PIN         0

static const struct device *const gpio_dev = DEVICE_DT_GET(DT_NODELABEL(gpio0));
static struct gpio_callback drdy_cb;

static struct k_sem data_ready_sem;

/* Ring buffer for ISR -> thread data transfer */
static volatile uint16_t ring_buf[RING_BUF_SIZE];
static volatile uint32_t head;
static volatile uint32_t tail;

static void adc_data_ready_callback(const struct device *dev,
                                     struct gpio_callback *cb,
                                     uint32_t pins)
{
    ARG_UNUSED(dev);
    ARG_UNUSED(cb);
    ARG_UNUSED(pins);

    /* Simulated ADC read */
    uint16_t sample = (uint16_t)(head * 100 + 42);

    uint32_t next_head = (head + 1) % RING_BUF_SIZE;
    if (next_head != tail) {
        ring_buf[head] = sample;
        head = next_head;
    }
    /* Signal processing thread — k_sem_give is ISR-safe */
    k_sem_give(&data_ready_sem);
}

static void processing_thread(void *p1, void *p2, void *p3)
{
    ARG_UNUSED(p1);
    ARG_UNUSED(p2);
    ARG_UNUSED(p3);

    for (int cycle = 0; cycle < NUM_CYCLES; cycle++) {
        k_sem_take(&data_ready_sem, K_FOREVER);

        /* Process all available samples */
        while (tail != head) {
            uint16_t sample = ring_buf[tail];
            tail = (tail + 1) % RING_BUF_SIZE;
            printk("[%d] Processed sample: %u\n", cycle, sample);
        }
    }

    printk("Processing complete (%d cycles)\n", NUM_CYCLES);

    /* Report the stack headroom left after the worst-case work */
    size_t unused;

    if (k_thread_stack_space_get(k_current_get(), &unused) == 0) {
        printk("Processing stack: %zu of %d bytes unused\n",
               unused, PROC_STACK_SIZE);
    }
}

K_THREAD_STACK_DEFINE(proc_stack, PROC_STACK_SIZE);
static struct k_thread proc_thread_data;

int main(void)
{
    int ret;

    k_sem_init(&data_ready_sem, 0, 1);

    if (!device_is_ready(gpio_dev)) {
        printk("GPIO device not ready\n");
        return -ENODEV;
    }

    /* Configure the data-ready interrupt: input pin, callback, rising edge */
    ret = gpio_pin_configure(gpio_dev, DRDY_PIN, GPIO_INPUT);
    if (ret < 0) {
        printk("gpio_pin_configure failed: %d\n", ret);
        return ret;
    }

    gpio_init_callback(&drdy_cb, adc_data_ready_callback, BIT(DRDY_PIN));
    ret = gpio_add_callback(gpio_dev, &drdy_cb);
    if (ret < 0) {
        printk("gpio_add_callback failed: %d\n", ret);
        return ret;
    }

    ret = gpio_pin_interrupt_configure(gpio_dev, DRDY_PIN, GPIO_INT_EDGE_RISING);
    if (ret < 0) {
        printk("gpio_pin_interrupt_configure failed: %d\n", ret);
        return ret;
    }

    k_thread_create(&proc_thread_data, proc_stack,
                    K_THREAD_STACK_SIZEOF(proc_stack),
                    processing_thread, NULL, NULL, NULL,
                    PROC_PRIORITY, 0, K_NO_WAIT);

    printk("ISR data collection started\n");

    /* Simulate the ADC asserting data-ready: each rising edge on the
     * emulated pin fires the GPIO interrupt callback.
     */
    for (int i = 0; i < NUM_CYCLES; i++) {
        gpio_emul_input_set(gpio_dev, DRDY_PIN, 1);
        k_msleep(100);
        gpio_emul_input_set(gpio_dev, DRDY_PIN, 0);
    }

    k_msleep(500);
    printk("Done\n");
    return 0;
}
