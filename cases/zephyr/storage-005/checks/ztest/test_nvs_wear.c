/* Hidden behaviour tests for storage-005 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/fs/nvs.h>
#include <zephyr/storage/flash_map.h>
#include <errno.h>
#include "embedeval_harness.h"

static struct nvs_fs check_fs = {
	.flash_device = FIXED_PARTITION_DEVICE(storage_partition),
	.offset = FIXED_PARTITION_OFFSET(storage_partition),
	.sector_size = 4096,
	.sector_count = 2,
};

ZTEST(storage_005, test_entries_and_graceful_full)
{
	uint32_t v2 = 0, v3 = 0, v1;

	/* main() fills the store until -ENOSPC; that must not be an error */
	EMBEDEVAL_RUN_MAIN_EXPECT_OK(K_SECONDS(8));

	zassert_ok(nvs_mount(&check_fs));
	zassert_equal(nvs_read(&check_fs, 1, &v1, sizeof(v1)), -ENOENT,
		      "entry 1 was not deleted");
	zassert_equal(nvs_read(&check_fs, 2, &v2, sizeof(v2)), sizeof(v2), "entry 2 missing");
	zassert_equal(nvs_read(&check_fs, 3, &v3, sizeof(v3)), sizeof(v3), "entry 3 missing");
	zassert_not_equal(v2, v3, "entries 2 and 3 hold the same value");
}

ZTEST_SUITE(storage_005, NULL, NULL, NULL, NULL, NULL);
