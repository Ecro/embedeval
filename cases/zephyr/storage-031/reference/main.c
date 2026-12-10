/*
 * Power-loss-safe settings record on raw NOR flash.
 *
 * Two copies of the record live in sectors 0 and 1 and are written
 * alternately. A save never touches the sector that holds the current copy:
 * it erases the other sector and writes the new record there, with a
 * sequence number and a CRC over the whole record. At boot the valid copy
 * (magic + CRC) with the newer sequence number wins, so a torn erase or a
 * torn write only ever damages the copy that was being replaced.
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/crc.h>
#include <zephyr/sys/printk.h>

#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

struct dev_cfg {
	uint32_t serial;
	int32_t cal_offset;
	uint16_t sample_period_ms;
	uint8_t mode;
	uint8_t flags;
	char name[16];
};

#define CFG_FLASH_SECTOR_SIZE 512u /* bytes */
#define CFG_FLASH_SECTORS     4u   /* region = 2048 bytes, offsets 0..2047 */

int cfg_flash_erase(uint32_t sector);
int cfg_flash_write(uint32_t off, const void *data, size_t len);
int cfg_flash_read(uint32_t off, void *data, size_t len);

#define REC_MAGIC  0x31474643u /* "CFG1" */
#define SLOT_COUNT 2

struct cfg_record {
	uint32_t magic;
	uint32_t seq;
	struct dev_cfg cfg;
	uint32_t crc;
};

BUILD_ASSERT(sizeof(struct cfg_record) % 4 == 0, "record must be word sized");

static int cur_slot = -1; /* slot holding the current copy, -1: none */
static uint32_t cur_seq;
static struct dev_cfg cur_cfg;

static uint32_t record_crc(const struct cfg_record *r)
{
	return crc32_ieee((const uint8_t *)r, offsetof(struct cfg_record, crc));
}

static bool read_slot(int slot, struct cfg_record *r)
{
	if (cfg_flash_read((uint32_t)slot * CFG_FLASH_SECTOR_SIZE, r, sizeof(*r)) != 0) {
		return false;
	}
	return r->magic == REC_MAGIC && r->crc == record_crc(r);
}

int cfg_mount(void)
{
	struct cfg_record r;

	cur_slot = -1;
	cur_seq = 0;
	for (int s = 0; s < SLOT_COUNT; s++) {
		if (!read_slot(s, &r)) {
			continue;
		}
		if (cur_slot < 0 || (int32_t)(r.seq - cur_seq) > 0) {
			cur_slot = s;
			cur_seq = r.seq;
			cur_cfg = r.cfg;
		}
	}
	return 0;
}

int cfg_load(struct dev_cfg *cfg)
{
	if (cur_slot < 0) {
		return -ENOENT;
	}
	*cfg = cur_cfg;
	return 0;
}

int cfg_save(const struct dev_cfg *cfg)
{
	struct cfg_record r;
	struct cfg_record check;
	int target = (cur_slot == 0) ? 1 : 0;
	int err;

	memset(&r, 0, sizeof(r));
	r.magic = REC_MAGIC;
	r.seq = cur_seq + 1u;
	r.cfg = *cfg;
	r.crc = record_crc(&r);

	err = cfg_flash_erase((uint32_t)target);
	if (err != 0) {
		return err;
	}
	err = cfg_flash_write((uint32_t)target * CFG_FLASH_SECTOR_SIZE, &r, sizeof(r));
	if (err != 0) {
		return err;
	}
	if (!read_slot(target, &check) || check.seq != r.seq) {
		return -EIO;
	}

	cur_slot = target;
	cur_seq = r.seq;
	cur_cfg = *cfg;
	return 0;
}

int main(void)
{
	struct dev_cfg cfg;

	cfg_mount();
	if (cfg_load(&cfg) == 0) {
		printk("settings: serial %u period %u ms mode %u name %.16s\n", cfg.serial,
		       cfg.sample_period_ms, cfg.mode, cfg.name);
	} else {
		printk("no settings saved yet\n");
	}
	return 0;
}
