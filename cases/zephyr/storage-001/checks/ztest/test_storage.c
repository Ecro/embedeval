/* Hidden behaviour tests for storage-001 (not shown to the model). */
#include <zephyr/ztest.h>
#include <errno.h>
#include <stdint.h>
#include <zephyr/fs/nvs.h>
#include <zephyr/storage/flash_map.h>

int nvs_store_init(void);
int nvs_store_put(uint16_t id, uint32_t value);
int nvs_store_get(uint16_t id, uint32_t *value);

#define SHORT_ID 9

static void *setup(void)
{
	/*
	 * Before the submission mounts, store a 2-byte item under SHORT_ID through
	 * a separate nvs_fs on the same partition (same layout as the prompt's).
	 * Reading it as a uint32_t is a short read, which must be an error.
	 */
	struct nvs_fs chk = {
		.flash_device = FIXED_PARTITION_DEVICE(storage_partition),
		.offset = FIXED_PARTITION_OFFSET(storage_partition),
		.sector_size = 4096,
		.sector_count = 2,
	};
	uint16_t half = 0xBEEF;

	zassert_ok(nvs_mount(&chk), "checker nvs_mount failed");
	zassert_equal(nvs_write(&chk, SHORT_ID, &half, sizeof(half)), sizeof(half));

	zassert_equal(nvs_store_init(), 0, "nvs_store_init() failed");
	return NULL;
}

ZTEST(storage_001, test_roundtrip)
{
	uint32_t v = 0;

	zassert_equal(nvs_store_put(1, 0xDEADBEEF), 0);
	zassert_equal(nvs_store_get(1, &v), 0);
	zassert_equal(v, 0xDEADBEEF, "read 0x%08x", v);
}

ZTEST(storage_001, test_overwrite_keeps_latest)
{
	uint32_t v = 0;

	zassert_equal(nvs_store_put(3, 0x11111111), 0);
	zassert_equal(nvs_store_put(3, 0x22222222), 0);
	zassert_equal(nvs_store_get(3, &v), 0);
	zassert_equal(v, 0x22222222, "read 0x%08x", v);
}

ZTEST(storage_001, test_ids_are_independent)
{
	uint32_t a = 0, b = 0;

	zassert_equal(nvs_store_put(4, 0xA5A5A5A5), 0);
	zassert_equal(nvs_store_put(5, 0x0000005A), 0);
	zassert_equal(nvs_store_get(4, &a), 0);
	zassert_equal(nvs_store_get(5, &b), 0);
	zassert_equal(a, 0xA5A5A5A5, "id 4 read 0x%08x", a);
	zassert_equal(b, 0x0000005A, "id 5 read 0x%08x", b);
}

ZTEST(storage_001, test_full_32_bits_survive)
{
	uint32_t v = 0;

	/* every byte distinct: a short read or truncation shows up */
	zassert_equal(nvs_store_put(6, 0x80FF7F01), 0);
	zassert_equal(nvs_store_get(6, &v), 0);
	zassert_equal(v, 0x80FF7F01, "read 0x%08x", v);
}

ZTEST(storage_001, test_missing_id_is_enoent)
{
	uint32_t v = 0x12345678;

	zassert_equal(nvs_store_get(77, &v), -ENOENT);
}

ZTEST(storage_001, test_value_survives_remount)
{
	uint32_t v = 0;

	zassert_equal(nvs_store_put(8, 0xC0FFEE00), 0);
	zassert_equal(nvs_store_init(), 0, "second nvs_store_init() failed");
	zassert_equal(nvs_store_get(8, &v), 0);
	zassert_equal(v, 0xC0FFEE00, "after remount read 0x%08x", v);
}

ZTEST(storage_001, test_short_item_is_an_error)
{
	uint32_t v = 0;
	int ret = nvs_store_get(SHORT_ID, &v);

	zassert_true(ret < 0, "a 2-byte item read as a uint32_t returned %d, not an error", ret);
}

ZTEST_SUITE(storage_001, NULL, setup, NULL, NULL, NULL);
