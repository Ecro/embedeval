Write the settings-storage module of a Zephyr RTOS 4.1 data-logger firmware (C). The device keeps one settings record:

```c
struct dev_cfg {
	uint32_t serial;
	int32_t cal_offset;
	uint16_t sample_period_ms;
	uint8_t mode;
	uint8_t flags;
	char name[16];
};
```

The settings live in a dedicated region of internal NOR flash that is reached only through these functions. The platform provides them; your file must declare them but must NOT define them:

```c
#define CFG_FLASH_SECTOR_SIZE 512u /* bytes */
#define CFG_FLASH_SECTORS     4u   /* region = 2048 bytes, offsets 0..2047 */

/* Sets every byte of sector `sector` (0..CFG_FLASH_SECTORS-1) to 0xFF. */
int cfg_flash_erase(uint32_t sector);
/* Programs `len` bytes at region offset `off`. `off` and `len` must be multiples
 * of 4 and every target byte must be erased (0xFF): a byte can be programmed only
 * once between two erases of its sector. Otherwise returns -EINVAL and programs
 * nothing. */
int cfg_flash_write(uint32_t off, const void *data, size_t len);
/* Reads `len` bytes at region offset `off`. */
int cfg_flash_read(uint32_t off, void *data, size_t len);
```

All three return 0 on success; called with valid arguments they do not fail. The region is blank (all 0xFF) when the device leaves the factory.

Implement:

```c
int cfg_mount(void);
int cfg_load(struct dev_cfg *cfg);
int cfg_save(const struct dev_cfg *cfg);
```

- `cfg_mount()` is called once at every boot, before any other `cfg_` function. RAM contents do not survive a reset. Returns 0.
- `cfg_load()` copies the current settings to `*cfg` and returns 0, or returns -ENOENT if no settings have been saved yet.
- `cfg_save()` makes `*cfg` the current settings and returns 0 once they are stored in flash.

Operating conditions: the device is battery powered and the battery can be pulled at any moment: during a `cfg_save()`, in the middle of a `cfg_flash_erase()` (the sector is then left as an unpredictable mix of erased bytes and its old contents) or in the middle of a `cfg_flash_write()` (then only part of the data is programmed and the rest stays erased). After a power loss the device simply boots again, and it may lose power again later, including during its next save.

After every boot, `cfg_load()` must return the settings of the last `cfg_save()` that returned 0, except that if power failed during a later `cfg_save()`, it may instead return the settings that call was saving.

`cfg_mount()`, `cfg_load()` and `cfg_save()` must not be `static`: the grader's tests call them. `main()` may simply call `cfg_mount()`, print the current settings (if any) with `printk`, and return 0.

Output ONLY the complete C source file.
