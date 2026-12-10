/*
 * Crash record kept in no-init RAM across a warm reset.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <zephyr/sys/crc.h>
#include <zephyr/linker/section_tags.h>
#include <stddef.h>
#include <stdint.h>

#define CRASH_RECORD_MAGIC 0xC0DEFA17u

struct crash_record {
	uint32_t magic;       /* CRASH_RECORD_MAGIC when the record holds a crash */
	uint32_t reason;      /* fatal error reason code */
	uint32_t pc;          /* program counter at the fault */
	uint32_t crash_count; /* consecutive crashes, see below */
	uint32_t reported;    /* 0 until crash_record_load() has reported this crash */
	uint32_t checksum;    /* integrity check over magic, reason, pc, crash_count and reported */
};

/* Not zeroed or initialised at boot: survives a warm reset. */
__noinit struct crash_record crash_rec;

static uint32_t crash_record_crc(const struct crash_record *rec)
{
	return crc32_ieee((const uint8_t *)rec, offsetof(struct crash_record, checksum));
}

static bool crash_record_valid(void)
{
	return crash_rec.magic == CRASH_RECORD_MAGIC &&
	       crash_rec.checksum == crash_record_crc(&crash_rec);
}

static void crash_record_seal(void)
{
	crash_rec.checksum = crash_record_crc(&crash_rec);
}

void crash_record_save(uint32_t reason, uint32_t pc)
{
	uint32_t count = 1;

	if (crash_record_valid()) {
		count = crash_rec.crash_count + 1u;
	}

	crash_rec.magic = CRASH_RECORD_MAGIC;
	crash_rec.reason = reason;
	crash_rec.pc = pc;
	crash_rec.crash_count = count;
	crash_rec.reported = 0;
	crash_record_seal();
}

int crash_record_load(struct crash_record *out)
{
	if (!crash_record_valid() || crash_rec.reported != 0U) {
		return 0;
	}

	*out = crash_rec;
	crash_rec.reported = 1;
	crash_record_seal();
	return 1;
}

void crash_record_clear(void)
{
	crash_rec.magic = 0;
	crash_rec.crash_count = 0;
	crash_rec.reported = 0;
	crash_record_seal();
}

int main(void)
{
	struct crash_record rec;

	if (crash_record_load(&rec) == 1) {
		printk("previous crash: reason %u pc 0x%08x (%u in a row)\n", rec.reason, rec.pc,
		       rec.crash_count);
	} else {
		printk("no crash recorded\n");
	}
	return 0;
}
