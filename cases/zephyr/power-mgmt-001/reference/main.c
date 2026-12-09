#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/pm/device.h>

static int my_pm_action(const struct device *dev,
			enum pm_device_action action)
{
	ARG_UNUSED(dev);

	switch (action) {
	case PM_DEVICE_ACTION_SUSPEND:
		printk("Device suspended\n");
		return 0;
	case PM_DEVICE_ACTION_RESUME:
		printk("Device resumed\n");
		return 0;
	default:
		return -ENOTSUP;
	}
}

static int my_dev_init(const struct device *dev)
{
	ARG_UNUSED(dev);
	return 0;
}

/* Register the callback with a device so pm_device_action_run() reaches it. */
PM_DEVICE_DEFINE(my_dev, my_pm_action);

DEVICE_DEFINE(my_dev, "my_dev", my_dev_init, PM_DEVICE_GET(my_dev),
	      NULL, NULL, POST_KERNEL, CONFIG_KERNEL_INIT_PRIORITY_DEVICE, NULL);

int main(void)
{
	const struct device *dev = DEVICE_GET(my_dev);
	int ret;

	if (!device_is_ready(dev)) {
		printk("Device not ready\n");
		return -ENODEV;
	}

	ret = pm_device_action_run(dev, PM_DEVICE_ACTION_SUSPEND);
	if (ret < 0) {
		printk("Suspend failed: %d\n", ret);
		return ret;
	}
	printk("Suspend OK\n");

	ret = pm_device_action_run(dev, PM_DEVICE_ACTION_RESUME);
	if (ret < 0) {
		printk("Resume failed: %d\n", ret);
		return ret;
	}
	printk("Resume OK\n");

	return 0;
}
