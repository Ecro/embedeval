Write a Zephyr application that updates a configuration atomically using NVS to prevent data corruption on power loss.

Requirements:
1. Include zephyr/fs/nvs.h, zephyr/storage/flash_map.h, and zephyr/kernel.h
2. Define two NVS IDs: CONFIG_ID_PRIMARY (e.g. 1) and CONFIG_ID_TEMP (e.g. 2)
3. Define the config struct exactly as `struct app_config { uint32_t version; uint32_t value; };`
4. Implement `int config_init(void);`, which mounts NVS with nvs_mount() (check the return value) and handles a leftover CONFIG_ID_TEMP as described in step 9. It returns 0 on success or a negative value. Use a global `struct nvs_fs` named `nvs` on the storage partition
5. Implement `int config_commit(const struct app_config *cfg);`, which performs the atomic update as follows (write-then-commit pattern) and returns 0 on success or a negative value:
   a. Write new config to CONFIG_ID_TEMP using nvs_write()
   b. Check nvs_write() return value
   c. Read back from CONFIG_ID_TEMP using nvs_read() and verify the readback matches
   d. Only if verification passes: write to CONFIG_ID_PRIMARY using nvs_write()
   e. Delete CONFIG_ID_TEMP using nvs_delete() after successful commit
6. Do NOT write directly to CONFIG_ID_PRIMARY in-place (that is not atomic)
7. In main(), call config_init() and then config_commit() with a new config; print "CONFIG COMMIT OK" after a successful atomic update
8. Print "CONFIG COMMIT FAILED: verify mismatch" if readback doesn't match
9. Handle the case where CONFIG_ID_TEMP already exists (from a previous interrupted write)
   by checking nvs_read() return value on startup, and delete it so the primary config stays as it was

Give `nvs`, `config_init` and `config_commit` external linkage (not `static`): the grader's tests call them and read the NVS entries back

Output ONLY the complete C source file.
