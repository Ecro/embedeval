/* Hidden behaviour tests for storage-007 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/fs/fs.h>
#include <zephyr/storage/flash_map.h>
#include <string.h>

extern struct fs_mount_t lfs_mnt;
int storage_mount(void);

#define PART_ID FIXED_PARTITION_ID(storage_partition)

static void scribble_partition(void)
{
	const struct flash_area *fa;
	static uint8_t junk[256];

	zassert_ok(flash_area_open(PART_ID, &fa));
	zassert_ok(flash_area_erase(fa, 0, fa->fa_size));
	memset(junk, 0x5A, sizeof(junk));
	zassert_ok(flash_area_write(fa, 0, junk, sizeof(junk)));
	flash_area_close(fa);
}

static void write_file(const char *path, const char *text)
{
	struct fs_file_t f;

	fs_file_t_init(&f);
	zassert_ok(fs_open(&f, path, FS_O_CREATE | FS_O_WRITE | FS_O_TRUNC), "open %s", path);
	zassert_equal(fs_write(&f, text, strlen(text)), (ssize_t)strlen(text));
	zassert_ok(fs_close(&f));
}

ZTEST(storage_007, test_recovers_then_keeps_data)
{
	struct fs_dirent st;
	struct fs_file_t f;
	char buf[16] = {0};

	/* without this flag LittleFS formats on its own and the recovery
	 * path under test never runs */
	zassert_true(lfs_mnt.flags & FS_MOUNT_FLAG_NO_FORMAT,
		     "lfs_mnt does not set FS_MOUNT_FLAG_NO_FORMAT");

	/* 1. garbage on flash: the first mount fails, storage_mount() must
	 *    format and mount */
	scribble_partition();
	zassert_ok(storage_mount(), "no recovery from an unformatted partition");
	write_file("/lfs/keep.txt", "persist");

	/* 2. a valid file system: storage_mount() must mount it as it is,
	 *    without formatting away the data */
	zassert_ok(fs_unmount(&lfs_mnt));
	zassert_ok(storage_mount(), "mounting an existing file system failed");
	zassert_ok(fs_stat("/lfs/keep.txt", &st), "existing data was lost: formatted needlessly?");
	fs_file_t_init(&f);
	zassert_ok(fs_open(&f, "/lfs/keep.txt", FS_O_READ));
	zassert_equal(fs_read(&f, buf, sizeof(buf) - 1), 7);
	zassert_ok(fs_close(&f));
	zassert_str_equal(buf, "persist");

	/* 3. blank again: recovery works more than once */
	zassert_ok(fs_unmount(&lfs_mnt));
	scribble_partition();
	zassert_ok(storage_mount(), "second recovery failed");
	write_file("/lfs/again.txt", "x");
	zassert_ok(fs_unmount(&lfs_mnt));
}

ZTEST_SUITE(storage_007, NULL, NULL, NULL, NULL, NULL);
