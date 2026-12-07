/* Hidden behaviour tests for storage-002 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/settings/settings.h>
#include "embedeval_harness.h"

static int direct_cb(const char *key, size_t len, settings_read_cb read_cb, void *cb_arg,
		     void *param)
{
	uint32_t *out = param;

	if (len != sizeof(*out)) {
		return -EINVAL;
	}
	return read_cb(cb_arg, out, sizeof(*out)) == sizeof(*out) ? 0 : -EIO;
}

ZTEST(storage_002, test_saves_42_under_app_mykey)
{
	uint32_t stale = 7, stored = 0;

	/* a stale value from a previous boot: main() must replace it */
	zassert_ok(settings_subsys_init());
	zassert_ok(settings_save_one("app/mykey", &stale, sizeof(stale)));

	EMBEDEVAL_RUN_MAIN_EXPECT_OK(K_SECONDS(5));

	zassert_ok(settings_load_subtree_direct("app/mykey", direct_cb, &stored));
	zassert_equal(stored, 42, "stored app/mykey is %u, not 42", stored);
}

ZTEST_SUITE(storage_002, NULL, NULL, NULL, NULL, NULL);
