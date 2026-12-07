/* Hidden behaviour tests for storage-008 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/fs/nvs.h>
#include <errno.h>

struct app_config {
	uint32_t version;
	uint32_t value;
};

extern struct nvs_fs nvs;
int config_init(void);
int config_commit(const struct app_config *cfg);

#define ID_PRIMARY 1
#define ID_TEMP    2

static void expect_primary(uint32_t version, uint32_t value)
{
	struct app_config got = {0};

	zassert_equal(nvs_read(&nvs, ID_PRIMARY, &got, sizeof(got)), sizeof(got),
		      "primary config missing");
	zassert_equal(got.version, version, "primary version %u", got.version);
	zassert_equal(got.value, value, "primary value 0x%x", got.value);
}

ZTEST(storage_008, test_commit_goes_through_temp)
{
	struct app_config cfg = {.version = 2, .value = 0xDEADBEEF};
	struct app_config hist = {0};

	zassert_ok(config_init());
	zassert_ok(config_commit(&cfg));
	expect_primary(2, 0xDEADBEEF);
	zassert_equal(nvs_read(&nvs, ID_TEMP, &hist, sizeof(hist)), -ENOENT,
		      "temp slot not deleted after the commit");
	/* the history of the temp id shows the staged copy */
	zassert_equal(nvs_read_hist(&nvs, ID_TEMP, &hist, sizeof(hist), 1), sizeof(hist),
		      "config was not staged in CONFIG_ID_TEMP");
	zassert_equal(hist.version, 2);
	zassert_equal(hist.value, 0xDEADBEEF);

	/* a second commit replaces the first */
	cfg.version = 3;
	cfg.value = 7;
	zassert_ok(config_commit(&cfg));
	expect_primary(3, 7);
}

ZTEST(storage_008, test_stale_temp_is_discarded)
{
	struct app_config good = {.version = 10, .value = 100};
	struct app_config stale = {.version = 11, .value = 0xBAD};
	struct app_config tmp;

	zassert_ok(config_init());
	zassert_ok(config_commit(&good));
	/* an update interrupted after staging, before the commit */
	zassert_equal(nvs_write(&nvs, ID_TEMP, &stale, sizeof(stale)), sizeof(stale));
	zassert_ok(config_init(), "config_init() failed with a stale temp entry");
	zassert_equal(nvs_read(&nvs, ID_TEMP, &tmp, sizeof(tmp)), -ENOENT,
		      "stale temp entry survived config_init()");
	expect_primary(10, 100);
}

ZTEST_SUITE(storage_008, NULL, NULL, NULL, NULL, NULL);
