Write a Zephyr RTOS application that stores and retrieves 32-bit values using NVS (Non-Volatile Storage).

Requirements:
1. Include zephyr/fs/nvs.h, zephyr/storage/flash_map.h, zephyr/kernel.h
2. Get the flash area using FIXED_PARTITION_DEVICE and FIXED_PARTITION_OFFSET for "storage_partition"
3. Define a struct nvs_fs and set:
   - flash_device to the partition device
   - offset to the partition offset
   - sector_size to 4096
   - sector_count to 2
4. Define NVS_ID as 1
5. Implement these functions with exactly these signatures (not `static`; the grader's tests call them):
   - `int nvs_store_init(void);` mounts NVS. Returns 0 on success or a negative errno.
   - `int nvs_store_put(uint16_t id, uint32_t value);` stores `value` under `id`. Returns 0 on success or a negative errno.
   - `int nvs_store_get(uint16_t id, uint32_t *value);` reads the value stored under `id`. Returns 0 on success, -ENOENT if nothing was ever stored under `id`, or another negative errno.
6. main() uses them: initialise, write 0xDEADBEEF under NVS_ID, read it back, verify it matches, and print success or failure with printk
7. Handle all errors with return codes

Use the Zephyr NVS API: nvs_mount, nvs_write, nvs_read, struct nvs_fs.

Output ONLY the complete C source file.
