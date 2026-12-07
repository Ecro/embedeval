/* Hidden behaviour tests for storage-004 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/storage/flash_map.h>
#include "embedeval_harness.h"

#define PART_ID FIXED_PARTITION_ID(storage_partition)

ZTEST(storage_004, test_erased_then_written)
{
	const struct flash_area *fa;
	uint32_t v;

	/* leave old data in the first sector, as a previous boot would */
	zassert_ok(flash_area_open(PART_ID, &fa));
	zassert_ok(flash_area_erase(fa, 0, 4096));
	v = 0x12345678;
	zassert_ok(flash_area_write(fa, 0, &v, sizeof(v)));
	v = 0;
	zassert_ok(flash_area_write(fa, 64, &v, sizeof(v)));
	flash_area_close(fa);

	EMBEDEVAL_RUN_MAIN_EXPECT_OK(K_SECONDS(5));

	zassert_ok(flash_area_open(PART_ID, &fa));
	zassert_ok(flash_area_read(fa, 0, &v, sizeof(v)));
	zassert_equal(v, 0xCAFEBABE, "offset 0 holds 0x%08x", v);
	/* the rest of the sector was erased, not left as it was */
	zassert_ok(flash_area_read(fa, 64, &v, sizeof(v)));
	zassert_equal(v, 0xFFFFFFFF, "sector not erased: offset 64 holds 0x%08x", v);
	flash_area_close(fa);
}

ZTEST_SUITE(storage_004, NULL, NULL, NULL, NULL, NULL);
