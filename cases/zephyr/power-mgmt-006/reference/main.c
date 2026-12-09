/*
 * Peripheral power gating using Zephyr PM device API.
 * Peripheral suspended when idle, resumed before the next access.
 */

#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/pm/device.h>

/* Mock peripheral: a static device with a PM action callback. */
static int mock_pm_action(const struct device *dev,
			  enum pm_device_action action)
{
	ARG_UNUSED(dev);

	switch (action) {
	case PM_DEVICE_ACTION_SUSPEND:
		printk("Peripheral gated\n");
		return 0;
	case PM_DEVICE_ACTION_RESUME:
		printk("Peripheral powered\n");
		return 0;
	default:
		return -ENOTSUP;
	}
}

static int mock_init(const struct device *dev)
{
	ARG_UNUSED(dev);
	return 0;
}

PM_DEVICE_DEFINE(mock_periph, mock_pm_action);

DEVICE_DEFINE(mock_periph, "mock_periph", mock_init,
	      PM_DEVICE_GET(mock_periph), NULL, NULL, POST_KERNEL,
	      CONFIG_KERNEL_INIT_PRIORITY_DEVICE, NULL);

static const struct device *const dev = DEVICE_GET(mock_periph);
static bool peripheral_active = true; /* devices start active after init */

static int peripheral_use(void)
{
	int ret;

	/* Only resume if currently suspended */
	if (!peripheral_active) {
		ret = pm_device_action_run(dev, PM_DEVICE_ACTION_RESUME);
		if (ret < 0 && ret != -EALREADY) {
			printk("Failed to resume peripheral: %d\n", ret);
			return ret;
		}
		peripheral_active = true;
	}

	/* Use the peripheral */
	printk("Using peripheral\n");

	/* Only suspend if currently active: gate it until the next use */
	if (peripheral_active) {
		ret = pm_device_action_run(dev, PM_DEVICE_ACTION_SUSPEND);
		if (ret < 0 && ret != -EALREADY) {
			printk("Failed to suspend peripheral: %d\n", ret);
			return ret;
		}
		peripheral_active = false;
	}

	return 0;
}

int main(void)
{
	printk("Peripheral power gating demo\n");

	if (!device_is_ready(dev)) {
		printk("Peripheral not ready\n");
		return -ENODEV;
	}

	/* Demonstrate periodic use with power gating between uses */
	for (int i = 0; i < 5; i++) {
		int ret = peripheral_use();

		if (ret < 0) {
			printk("peripheral_use failed: %d\n", ret);
		}

		/* Peripheral is now suspended — saving power during sleep */
		k_sleep(K_MSEC(1000));
	}

	return 0;
}
