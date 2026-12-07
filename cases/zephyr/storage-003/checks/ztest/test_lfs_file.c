/* Hidden behaviour tests for storage-003 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/fs/fs.h>
#include <zephyr/fs/littlefs.h>
#include <zephyr/storage/flash_map.h>
#include <string.h>
#include "embedeval_harness.h"

FS_LITTLEFS_DECLARE_DEFAULT_CONFIG(check_lfs);

/* For a main() that unmounts when done: remount without formatting. */
static struct fs_mount_t check_mnt = {
	.type = FS_LITTLEFS,
	.fs_data = &check_lfs,
	.storage_dev = (void *)FIXED_PARTITION_ID(storage_partition),
	.mnt_point = "/lfs",
	.flags = FS_MOUNT_FLAG_NO_FORMAT,
};

ZTEST(storage_003, test_file_holds_hello)
{
	struct fs_statvfs st;
	struct fs_file_t f;
	char buf[16] = {0};

	EMBEDEVAL_RUN_MAIN_EXPECT_OK(K_SECONDS(5));

	if (fs_statvfs("/lfs", &st) != 0) {
		zassert_ok(fs_mount(&check_mnt), "/lfs holds no LittleFS file system");
	}

	/* read through a new handle: the data must be on the file system */
	fs_file_t_init(&f);
	zassert_ok(fs_open(&f, "/lfs/test.txt", FS_O_READ), "/lfs/test.txt not found");
	zassert_equal(fs_read(&f, buf, sizeof(buf) - 1), 5, "file is not 5 bytes long");
	zassert_ok(fs_close(&f));
	zassert_str_equal(buf, "hello");
}

ZTEST_SUITE(storage_003, NULL, NULL, NULL, NULL, NULL);
