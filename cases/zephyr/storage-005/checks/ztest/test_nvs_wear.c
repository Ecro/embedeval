/* Hidden behaviour tests for storage-005 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/fs/nvs.h>
#include <zephyr/storage/flash_map.h>
#include <errno.h>
#include <string.h>
#include "embedeval_harness.h"

/* room main() finds: enough for its three entries and a delete, then full */
#define PREFILL_LEFT 72

static struct nvs_fs check_fs = {
	.flash_device = FIXED_PARTITION_DEVICE(storage_partition),
	.offset = FIXED_PARTITION_OFFSET(storage_partition),
	.sector_size = 4096,
	.sector_count = 2,
};

/* Fill the store with entries main() never touches until only a little
 * room is left, so main()'s own writes run into a full store: running out of
 * space must then be handled (warn/skip), not turned into an error.
 */
static void prefill_store(void)
{
	static uint8_t blob[32];
	uint16_t id = 0xF000;
	ssize_t free_space;

	zassert_ok(nvs_mount(&check_fs));
	zassert_ok(nvs_clear(&check_fs));
	zassert_ok(nvs_mount(&check_fs));
	memset(blob, 0xA5, sizeof(blob));
	while ((free_space = nvs_calc_free_space(&check_fs)) >= PREFILL_LEFT + 40) {
		blob[0] = (uint8_t)id;
		zassert_equal(nvs_write(&check_fs, id++, blob, sizeof(blob)), sizeof(blob));
	}
	while ((free_space = nvs_calc_free_space(&check_fs)) >= PREFILL_LEFT + 12) {
		uint32_t v = id;

		zassert_equal(nvs_write(&check_fs, id++, &v, sizeof(v)), sizeof(v));
	}
	/* Leave a remainder that a 4-byte entry (12 bytes with its header)
	 * cannot fill exactly: main()'s writes then end in -ENOSPC unless a
	 * free-space check stops them first.
	 */
	{
		static uint8_t pad[12];
		size_t len = (size_t)((free_space - 8 - 8) % 12);

		if (len == 0) {
			len = 12;
		}
		zassert_equal(nvs_write(&check_fs, id++, pad, len), len);
	}
	free_space = nvs_calc_free_space(&check_fs);
	zassert_true(free_space >= 48, "nvs_calc_free_space: %d", (int)free_space);
}

ZTEST(storage_005, test_entries_and_graceful_full)
{
	uint32_t v2 = 0, v3 = 0, v1;

	prefill_store();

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
