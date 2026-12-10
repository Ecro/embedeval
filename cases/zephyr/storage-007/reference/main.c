#include <zephyr/kernel.h>
#include <zephyr/fs/fs.h>
#include <zephyr/fs/littlefs.h>
#include <zephyr/storage/flash_map.h>
#include <string.h>

#define STORAGE_PARTITION storage_partition
#define STORAGE_PARTITION_ID FIXED_PARTITION_ID(STORAGE_PARTITION)

FS_LITTLEFS_DECLARE_DEFAULT_CONFIG(cstorage);

struct fs_mount_t lfs_mnt = {
	.type = FS_LITTLEFS,
	.fs_data = &cstorage,
	.storage_dev = (void *)STORAGE_PARTITION_ID,
	.mnt_point = "/lfs",
	/* Report a bad partition instead of formatting it behind our back */
	.flags = FS_MOUNT_FLAG_NO_FORMAT,
};

int storage_mount(void)
{
	int ret = fs_mount(&lfs_mnt);

	if (ret < 0) {
		printk("fs_mount: %d\n", ret);
		printk("Mount failed, formatting...\n");

		ret = fs_mkfs(FS_LITTLEFS, (uintptr_t)STORAGE_PARTITION_ID,
			      NULL, 0);
		if (ret < 0) {
			printk("Format failed: %d\n", ret);
			return ret;
		}

		ret = fs_mount(&lfs_mnt);
		if (ret < 0) {
			printk("Remount failed: %d\n", ret);
			return ret;
		}
	}

	return 0;
}

int main(void)
{
	int ret;
	struct fs_file_t file;

	ret = storage_mount();
	if (ret < 0) {
		return ret;
	}

	printk("FS MOUNTED OK\n");

	/* Write a test file to verify filesystem is functional */
	fs_file_t_init(&file);
	ret = fs_open(&file, "/lfs/test.txt",
		      FS_O_CREATE | FS_O_WRITE | FS_O_TRUNC);
	if (ret < 0) {
		printk("fs_open failed: %d\n", ret);
		return ret;
	}

	const char *msg = "hello";
	ret = fs_write(&file, msg, strlen(msg));
	if (ret < 0) {
		printk("fs_write failed: %d\n", ret);
		fs_close(&file);
		return ret;
	}

	fs_close(&file);
	printk("Test file written OK\n");

	return 0;
}
