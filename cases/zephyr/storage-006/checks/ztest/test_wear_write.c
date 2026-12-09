/* Hidden behaviour tests for storage-006 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/storage/flash_map.h>
#include <string.h>
#include "embedeval_harness.h"

#define PART_ID      FIXED_PARTITION_ID(storage_partition)
#define STALE_BYTE   0x5A
#define SECTOR_BYTES 4096

/*
 * Flash keeps old contents until a sector is erased, and the simulator, like
 * real NOR flash, rejects a write over bytes that are not erased. Leave stale
 * data in the whole partition: main() can only store its records if it erases
 * a sector before writing to it.
 */
ZTEST(storage_006, test_erases_before_writing)
{
	const struct flash_area *fa;
	static uint8_t buf[256];
	bool stored = false;

	zassert_ok(flash_area_open(PART_ID, &fa));
	zassert_ok(flash_area_erase(fa, 0, fa->fa_size));
	memset(buf, STALE_BYTE, sizeof(buf));
	for (off_t off = 0; off < (off_t)fa->fa_size; off += sizeof(buf)) {
		zassert_ok(flash_area_write(fa, off, buf, sizeof(buf)));
	}

	EMBEDEVAL_RUN_MAIN_EXPECT_OK(K_SECONDS(5));

	/* some sector was erased (holds 0xFF) and then written (holds data) */
	for (off_t sec = 0; sec < (off_t)fa->fa_size && !stored; sec += SECTOR_BYTES) {
		bool erased = false, data = false;

		for (off_t off = 0; off < SECTOR_BYTES; off += sizeof(buf)) {
			zassert_ok(flash_area_read(fa, sec + off, buf, sizeof(buf)));
			for (size_t i = 0; i < sizeof(buf); i++) {
				erased |= buf[i] == 0xFF;
				data |= buf[i] != 0xFF && buf[i] != STALE_BYTE;
			}
		}
		stored = erased && data;
	}
	flash_area_close(fa);
	zassert_true(stored, "no record reached flash: was the sector erased before writing?");
}

ZTEST_SUITE(storage_006, NULL, NULL, NULL, NULL, NULL);
