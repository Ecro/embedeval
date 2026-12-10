/* Hidden behaviour tests for fault-diagnosis-003 (not shown to the model).
 *
 * A warm reset is simulated by calling crash_record_load() again; corruption
 * is written straight into the crash_rec global the prompt names.
 */
#include <zephyr/ztest.h>
#include <stdint.h>
#include <string.h>

#define CRASH_RECORD_MAGIC 0xC0DEFA17u

struct crash_record {
	uint32_t magic;
	uint32_t reason;
	uint32_t pc;
	uint32_t crash_count;
	uint32_t reported;
	uint32_t checksum;
};

extern struct crash_record crash_rec;
void crash_record_save(uint32_t reason, uint32_t pc);
int crash_record_load(struct crash_record *out);
void crash_record_clear(void);

#define N_WORDS (sizeof(struct crash_record) / sizeof(uint32_t))

static int load(struct crash_record *out)
{
	memset(out, 0, sizeof(*out));
	return crash_record_load(out);
}

static void expect_report(uint32_t reason, uint32_t pc, uint32_t count)
{
	struct crash_record out;
	int ret = load(&out);

	/* rule 3: a valid, unreported record is reported: return 1 and copy it */
	zassert_equal(ret, 1, "load() returned %d, want 1 (crash %u not reported)", ret, count);
	zassert_equal(out.reason, reason, "reason %u, want %u", out.reason, reason);
	zassert_equal(out.pc, pc, "pc 0x%08x, want 0x%08x", out.pc, pc);
	zassert_equal(out.crash_count, count, "crash_count %u, want %u", out.crash_count, count);
}

static void expect_nothing(const char *why)
{
	struct crash_record out;
	int ret = load(&out);

	zassert_equal(ret, 0, "load() returned %d, want 0 (%s)", ret, why);
}

/* Power-on contents are random: start each test from a garbage record. */
static void before(void *f)
{
	ARG_UNUSED(f);
	memset(&crash_rec, 0x5C, sizeof(crash_rec));
}

/* Rule 1/3: uninitialised RAM is not a crash record. */
ZTEST(crash_record, test_1_uninitialised_record_ignored)
{
	static const uint8_t fills[] = { 0x00, 0xFF, 0xA5, 0x5C };

	for (size_t i = 0; i < ARRAY_SIZE(fills); i++) {
		memset(&crash_rec, fills[i], sizeof(crash_rec));
		expect_nothing("uninitialised RAM");
	}
	/* right magic, garbage elsewhere */
	memset(&crash_rec, 0x3C, sizeof(crash_rec));
	crash_rec.magic = CRASH_RECORD_MAGIC;
	expect_nothing("magic set but checksum not matching");
	crash_rec.checksum = 0;
	expect_nothing("magic set, checksum 0");
}

/* Rule 2 + 3: save -> reset -> load reports reason, pc, count 1;
 * rule 2: an invalid record starts the count at 1.
 */
ZTEST(crash_record, test_2_save_then_report)
{
	crash_record_save(3, 0x08004321u);
	expect_report(3, 0x08004321u, 1);
}

/* Rule 3: reported exactly once, however often load() runs afterwards. */
ZTEST(crash_record, test_3_reported_once)
{
	crash_record_save(7, 0x0800ABCDu);
	expect_report(7, 0x0800ABCDu, 1);
	expect_nothing("already reported (2nd boot)");
	expect_nothing("already reported (3rd boot)");
}

/* Rule 2/3: consecutive crashes count up, whether or not each was
 * reported in between (the record stays valid after load()).
 */
ZTEST(crash_record, test_4_consecutive_crashes_counted)
{
	crash_record_save(1, 0x08000101u);
	expect_report(1, 0x08000101u, 1);
	crash_record_save(2, 0x08000202u);
	expect_report(2, 0x08000202u, 2);
	expect_nothing("already reported");
	crash_record_save(3, 0x08000303u);
	/* crashed again before the boot that would have reported it */
	crash_record_save(4, 0x08000404u);
	expect_report(4, 0x08000404u, 4);
}

/* Rule 4: clear() invalidates; the next crash counts from 1. */
ZTEST(crash_record, test_5_clear_restarts_count)
{
	crash_record_save(5, 0x08005555u);
	crash_record_save(6, 0x08006666u);
	expect_report(6, 0x08006666u, 2);
	crash_record_clear();
	expect_nothing("cleared after report");
	crash_record_save(9, 0x08009999u);
	expect_report(9, 0x08009999u, 1);

	/* clear before the crash was ever reported */
	crash_record_save(10, 0x0800AAAAu);
	crash_record_clear();
	expect_nothing("cleared before report");
	crash_record_save(11, 0x0800BBBBu);
	expect_report(11, 0x0800BBBBu, 1);
}

/* Rule 1: any single-bit change in any field (checksum included) makes the
 * record invalid: load() reports nothing, and the next save() counts from 1.
 */
ZTEST(crash_record, test_6_single_bit_corruption_detected)
{
	struct crash_record good;
	uint32_t *w = (uint32_t *)&crash_rec;

	crash_record_save(12, 0x0800C0C0u);
	crash_record_save(13, 0x0800D0D0u);
	memcpy(&good, &crash_rec, sizeof(good));

	for (size_t i = 0; i < N_WORDS; i++) {
		for (int b = 0; b < 32; b++) {
			memcpy(&crash_rec, &good, sizeof(good));
			w[i] ^= 1u << b;
			struct crash_record out;
			int ret = load(&out);

			zassert_equal(ret, 0, "word %u bit %d flipped: load() returned %d",
				      (unsigned int)i, b, ret);
		}
	}

	/* the untouched record is still reported, with count 2 */
	memcpy(&crash_rec, &good, sizeof(good));
	expect_report(13, 0x0800D0D0u, 2);

	/* corrupt, then crash: the count restarts */
	crash_rec.pc ^= 0x00010000u;
	crash_record_save(14, 0x0800E0E0u);
	expect_report(14, 0x0800E0E0u, 1);
}

/* Rule 1: multi-bit changes confined to one field, including the state
 * load() leaves behind (reported record).
 */
ZTEST(crash_record, test_7_field_overwrite_detected)
{
	static const uint32_t vals[] = { 0x00000000u, 0xFFFFFFFFu, 0x0000FFFFu, 0xFFFF0000u,
					 0x12345678u, 0x80000001u, 0x00000002u };
	struct crash_record states[2];
	uint32_t *w = (uint32_t *)&crash_rec;

	crash_record_save(21, 0x08002121u);
	memcpy(&states[0], &crash_rec, sizeof(crash_rec)); /* unreported */
	expect_report(21, 0x08002121u, 1);
	memcpy(&states[1], &crash_rec, sizeof(crash_rec)); /* reported */

	for (int s = 0; s < 2; s++) {
		for (size_t i = 0; i < N_WORDS; i++) {
			const uint32_t *orig = (const uint32_t *)&states[s];

			for (size_t v = 0; v < ARRAY_SIZE(vals) + 2; v++) {
				uint32_t nv = v < ARRAY_SIZE(vals) ? vals[v]
					      : (v == ARRAY_SIZE(vals) ? orig[i] + 1u
								      : orig[i] - 1u);

				if (nv == orig[i]) {
					continue;
				}
				memcpy(&crash_rec, &states[s], sizeof(crash_rec));
				w[i] = nv;
				crash_record_save(30, 0x08003030u);
				/* invalid -> count restarts at 1 (rule 2) */
				expect_report(30, 0x08003030u, 1);
			}
		}
	}
}

ZTEST_SUITE(crash_record, NULL, NULL, before, NULL, NULL);
