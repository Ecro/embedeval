/* Hidden behaviour tests for storage-031 (not shown to the model).
 *
 * The platform's flash functions are simulated here. A "power cut" can be
 * armed at any flash operation (erase or write): the operation is then done
 * not at all, or partly (a prefix of the words of a write; half, the other
 * half, every other word or every other byte of an erase), and every later flash call does
 * nothing (the CPU is dead) until the test "reboots" the device. Code that keeps
 * calling the dead flash (e.g. erasing again until a sector reads back blank) is
 * stopped after DEAD_CALL_LIMIT such calls by a longjmp back into the test, as
 * the power cut would have stopped it; the flash image is then judged as usual.
 *
 * A reboot restores a flash image, first running the module once on a
 * different (decoy) image so that nothing it remembered in RAM from before
 * can stand in for what is in flash ("RAM contents do not survive a reset"),
 * and then calls cfg_mount().
 */
#include <zephyr/ztest.h>

#include <errno.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

struct dev_cfg {
	uint32_t serial;
	int32_t cal_offset;
	uint16_t sample_period_ms;
	uint8_t mode;
	uint8_t flags;
	char name[16];
};

int cfg_mount(void);
int cfg_load(struct dev_cfg *cfg);
int cfg_save(const struct dev_cfg *cfg);

#define SECTOR_SIZE 512u
#define SECTORS     4u
#define REGION      (SECTOR_SIZE * SECTORS)

/* ---------------- simulated flash ---------------- */

enum { OP_ERASE = 1, OP_WRITE = 2 };
#define MAX_OPS       512
#define ERASE_PARTIAL 5 /* variants: none, first half, second half, every other word,
                         * every other byte */

static uint8_t flash[REGION];
static int op_count;
static int cut_at = -1;
static int cut_variant;
static bool dead;
static unsigned int dead_calls;
static jmp_buf cut_jmp;
static bool cut_jmp_armed;
#define DEAD_CALL_LIMIT 10000u
static struct {
	uint8_t type;
	uint32_t words;
} op_log[MAX_OPS];

static void arm(int at, int variant)
{
	op_count = 0;
	cut_at = at;
	cut_variant = variant;
	dead = false;
	dead_calls = 0;
}

/* A flash call after the power cut: the CPU is dead. Ignored (as before) up to
 * DEAD_CALL_LIMIT calls, then the run is abandoned where the cut happened. */
static void dead_call(void)
{
	if (++dead_calls > DEAD_CALL_LIMIT && cut_jmp_armed) {
		cut_jmp_armed = false;
		longjmp(cut_jmp, 1);
	}
}

/* Run `stmt`, in which a power cut is armed; a run abandoned by dead_call()
 * resumes after it. */
#define RUN_CUT(stmt)                                                                      \
	do {                                                                               \
		if (setjmp(cut_jmp) == 0) {                                                \
			cut_jmp_armed = true;                                              \
			stmt;                                                              \
		}                                                                          \
		cut_jmp_armed = false;                                                     \
	} while (0)

static void log_op(int idx, uint8_t type, uint32_t words)
{
	if (idx < MAX_OPS) {
		op_log[idx].type = type;
		op_log[idx].words = words;
	}
}

int cfg_flash_erase(uint32_t sector)
{
	if (sector >= SECTORS) {
		return -EINVAL;
	}
	if (dead) {
		dead_call();
		return 0;
	}
	int idx = op_count++;
	uint8_t *s = &flash[sector * SECTOR_SIZE];

	log_op(idx, OP_ERASE, SECTOR_SIZE / 4u);
	if (idx == cut_at) {
		dead = true;
		switch (cut_variant) {
		case 1:
			memset(s, 0xFF, SECTOR_SIZE / 2u);
			break;
		case 2:
			memset(s + SECTOR_SIZE / 2u, 0xFF, SECTOR_SIZE / 2u);
			break;
		case 3:
			for (uint32_t w = 0; w < SECTOR_SIZE / 4u; w += 2u) {
				memset(s + 4u * w, 0xFF, 4u);
			}
			break;
		case 4:
			for (uint32_t b = 1; b < SECTOR_SIZE; b += 2u) {
				s[b] = 0xFF;
			}
			break;
		default:
			break;
		}
		return 0;
	}
	memset(s, 0xFF, SECTOR_SIZE);
	return 0;
}

int cfg_flash_write(uint32_t off, const void *data, size_t len)
{
	if ((off % 4u) != 0u || (len % 4u) != 0u || off > REGION || len > REGION - off) {
		return -EINVAL;
	}
	if (dead) {
		dead_call();
		return 0;
	}
	for (size_t i = 0; i < len; i++) {
		if (flash[off + i] != 0xFF) {
			return -EINVAL;
		}
	}
	if (len == 0u) {
		return 0;
	}
	int idx = op_count++;

	log_op(idx, OP_WRITE, (uint32_t)(len / 4u));
	if (idx == cut_at) {
		dead = true;
		memcpy(&flash[off], data, 4u * (size_t)cut_variant);
		return 0;
	}
	memcpy(&flash[off], data, len);
	return 0;
}

int cfg_flash_read(uint32_t off, void *data, size_t len)
{
	if (off > REGION || len > REGION - off) {
		return -EINVAL;
	}
	if (dead) {
		dead_call();
	}
	memcpy(data, &flash[off], len);
	return 0;
}

/* ---------------- helpers ---------------- */

static struct dev_cfg make_cfg(uint32_t n)
{
	struct dev_cfg c;

	memset(&c, 0, sizeof(c));
	c.serial = 0x51A70000u + n;
	c.cal_offset = -1000 - (int32_t)(n * 37u);
	c.sample_period_ms = (uint16_t)(100u + n);
	c.mode = (uint8_t)(n % 7u);
	c.flags = (uint8_t)(0xA0u ^ n);
	snprintf(c.name, sizeof(c.name), "unit-%u", (unsigned int)n);
	return c;
}

static bool cfg_eq(const struct dev_cfg *a, const struct dev_cfg *b)
{
	return a->serial == b->serial && a->cal_offset == b->cal_offset &&
	       a->sample_period_ms == b->sample_period_ms && a->mode == b->mode &&
	       a->flags == b->flags && memcmp(a->name, b->name, sizeof(a->name)) == 0;
}

#define DECOY_N 9999u

/* Power the device up with flash = image (see the file comment); the power
 * cut (op index counted from the start of cfg_mount) is armed for the boot.
 */
static void power_up(const uint8_t *image, int at, int variant)
{
	static uint8_t saved[REGION];
	struct dev_cfg decoy = make_cfg(DECOY_N);

	memcpy(saved, image, REGION);
	arm(-1, 0);
	memset(flash, 0xFF, REGION);
	cfg_mount();
	cfg_save(&decoy);
	memcpy(flash, saved, REGION);
	arm(at, variant);
	cfg_mount();
}

static void reboot(void)
{
	power_up(flash, -1, 0);
}

/* Blank flash, boot, then n complete saves of make_cfg(0..n-1). */
static void build_history(uint32_t n)
{
	static uint8_t blank[REGION];

	memset(blank, 0xFF, REGION);
	power_up(blank, -1, 0);
	for (uint32_t i = 0; i < n; i++) {
		struct dev_cfg c = make_cfg(i);

		zassert_equal(cfg_save(&c), 0, "history save %u failed", i);
	}
}

/* Operations of one uncut run, copied out of op_log. */
struct op_trace {
	int n;
	uint8_t type[MAX_OPS];
	uint32_t words[MAX_OPS];
};

static void take_trace(struct op_trace *t)
{
	t->n = op_count;
	zassert_true(op_count < MAX_OPS, "%d flash operations in one save", op_count);
	for (int i = 0; i < op_count; i++) {
		t->type[i] = op_log[i].type;
		t->words[i] = op_log[i].words;
	}
}

static int variants_of(const struct op_trace *t, int op)
{
	if (t->type[op] == OP_ERASE) {
		return ERASE_PARTIAL;
	}
	return (int)t->words[op]; /* 0 .. words-1 words programmed */
}

/* Is the result of cfg_load() allowed after a power cut? */
static bool allowed(int r, const struct dev_cfg *got, const struct dev_cfg *last_ok,
		    const struct dev_cfg *pending1, const struct dev_cfg *pending2)
{
	if (r == -ENOENT) {
		return last_ok == NULL;
	}
	if (r != 0) {
		return false;
	}
	if (last_ok != NULL && cfg_eq(got, last_ok)) {
		return true;
	}
	if (pending1 != NULL && cfg_eq(got, pending1)) {
		return true;
	}
	return pending2 != NULL && cfg_eq(got, pending2);
}

/* ---------------- tests ---------------- */

/* Function: blank region -> -ENOENT; cfg_load returns what cfg_save stored,
 * also after a reboot ("RAM contents do not survive a reset"), across many
 * saves (any wear-levelling / log wrap included).
 */
ZTEST(cfg_powerloss, test_1_roundtrip_and_reboot)
{
	struct dev_cfg got;

	build_history(0);
	zassert_equal(cfg_load(&got), -ENOENT, "blank flash: cfg_load must return -ENOENT");

	for (uint32_t i = 0; i < 120; i++) {
		struct dev_cfg c = make_cfg(i);

		zassert_equal(cfg_save(&c), 0, "save %u returned an error", i);
		zassert_equal(cfg_load(&got), 0, "load after save %u failed", i);
		zassert_true(cfg_eq(&got, &c), "load after save %u: wrong settings", i);
		if ((i % 3u) == 0u) {
			reboot();
			zassert_equal(cfg_load(&got), 0, "save %u lost by a reboot", i);
			zassert_true(cfg_eq(&got, &c),
				     "after save %u and a reboot: wrong settings (serial 0x%08x)",
				     i, got.serial);
		}
	}
}

/* Condition: "the battery can be pulled at any moment ... in the middle of a
 * cfg_flash_erase() ... or of a cfg_flash_write()". Requirement: after the
 * boot, cfg_load() gives the last successfully saved settings or the ones
 * being saved: never garbage, never "nothing" once a save completed. Then
 * the device keeps working: the next save must succeed and survive a reboot.
 * Every flash operation of the save is cut, with every partial variant,
 * after 0..60 earlier saves (so a cut also lands on sector switches).
 */
ZTEST(cfg_powerloss, test_2_power_cut_at_every_step)
{
	static uint8_t before[REGION];
	static uint8_t cut_image[REGION];
	static struct op_trace tr;
	unsigned int scenarios = 0;

	for (uint32_t hist = 0; hist <= 60; hist++) {
		struct dev_cfg last = make_cfg(hist > 0 ? hist - 1 : 0);
		struct dev_cfg next = make_cfg(1000u + hist);
		struct dev_cfg after = make_cfg(2000u + hist);
		struct dev_cfg got;

		build_history(hist);
		memcpy(before, flash, REGION);

		/* dry run: the flash operations of one uncut save */
		power_up(before, -1, 0);
		arm(-1, 0);
		zassert_equal(cfg_save(&next), 0, "history %u: save failed", hist);
		zassert_true(op_count > 0, "cfg_save() did not program flash");
		take_trace(&tr);

		for (int op = 0; op < tr.n; op++) {
			for (int v = 0; v < variants_of(&tr, op); v++) {
				int r;

				power_up(before, -1, 0);
				arm(op, v);
				RUN_CUT((void)cfg_save(&next));
				memcpy(cut_image, flash, REGION);
				scenarios++;

				power_up(cut_image, -1, 0);
				r = cfg_load(&got);
				zassert_true(allowed(r, &got, hist > 0 ? &last : NULL, &next, NULL),
					     "history %u, power cut at flash op %d (%s, variant %d): "
					     "cfg_load returned %d, serial 0x%08x (old 0x%08x, new "
					     "0x%08x)",
					     hist, op, tr.type[op] == OP_ERASE ? "erase" : "write", v,
					     r, r == 0 ? got.serial : 0u, hist > 0 ? last.serial : 0u,
					     next.serial);

				/* the device keeps working after the power loss */
				zassert_equal(cfg_save(&after), 0,
					      "history %u, cut at op %d/%d: next save failed", hist,
					      op, v);
				reboot();
				zassert_equal(cfg_load(&got), 0,
					      "history %u, cut at op %d/%d: next save lost", hist, op,
					      v);
				zassert_true(cfg_eq(&got, &after),
					     "history %u, cut at op %d/%d: next save not loaded "
					     "(serial 0x%08x)",
					     hist, op, v, got.serial);
			}
		}
	}
	zassert_true(scenarios > 60, "only %u power-cut scenarios ran", scenarios);
}

/* Condition: "it may lose power again later, including during its next
 * save" (a boot after a power loss included). The first save is cut at every
 * step; then, from each resulting flash image, the boot and the next save
 * are cut at every step. cfg_load() must still give the last completed
 * settings or one of the two that were being saved, and a later complete
 * save must work.
 */
ZTEST(cfg_powerloss, test_3_second_power_cut_after_recovery)
{
	static uint8_t before[REGION];
	static uint8_t cut1[REGION];
	static uint8_t cut2[REGION];
	static struct op_trace tr1;
	static struct op_trace tr2;
	static const uint32_t hists[] = {1, 2, 5, 17};

	for (size_t h = 0; h < ARRAY_SIZE(hists); h++) {
		uint32_t hist = hists[h];
		struct dev_cfg last = make_cfg(hist - 1);
		struct dev_cfg b = make_cfg(3000u + hist);
		struct dev_cfg c = make_cfg(4000u + hist);
		struct dev_cfg d = make_cfg(5000u + hist);
		struct dev_cfg got;

		build_history(hist);
		memcpy(before, flash, REGION);
		power_up(before, -1, 0);
		arm(-1, 0);
		zassert_equal(cfg_save(&b), 0);
		take_trace(&tr1);

		for (int op1 = 0; op1 < tr1.n; op1++) {
			for (int v1 = 0; v1 < variants_of(&tr1, op1); v1++) {
				power_up(before, -1, 0);
				arm(op1, v1);
				RUN_CUT((void)cfg_save(&b));
				memcpy(cut1, flash, REGION);

				/* dry run of boot + next save from cut1 */
				power_up(cut1, -1, 0);
				zassert_equal(cfg_save(&c), 0, "save after a power cut failed");
				take_trace(&tr2);

				for (int op2 = 0; op2 < tr2.n; op2++) {
					for (int v2 = 0; v2 < variants_of(&tr2, op2); v2++) {
						int r;

						/* boot (mount) and save, power cut inside */
						RUN_CUT(power_up(cut1, op2, v2);
							(void)cfg_save(&c));
						memcpy(cut2, flash, REGION);

						power_up(cut2, -1, 0);
						r = cfg_load(&got);
						zassert_true(
							allowed(r, &got, &last, &b, &c),
							"history %u, cuts at op %d/%d then %d/%d: "
							"cfg_load returned %d, serial 0x%08x",
							hist, op1, v1, op2, v2, r,
							r == 0 ? got.serial : 0u);

						zassert_equal(cfg_save(&d), 0,
							      "save after two power cuts failed");
						reboot();
						zassert_equal(cfg_load(&got), 0);
						zassert_true(cfg_eq(&got, &d),
							     "history %u, cuts %d/%d %d/%d: last "
							     "save not loaded",
							     hist, op1, v1, op2, v2);
					}
				}
			}
		}
	}
}

ZTEST_SUITE(cfg_powerloss, NULL, NULL, NULL, NULL, NULL);
