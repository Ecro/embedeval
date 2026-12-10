Write a Zephyr RTOS application implementing a complete OTA update flow with rollback safety using a state machine. Use Zephyr's flash_img API to write the image and MCUboot's API to mark and confirm it.

Requirements:
1. Include zephyr/kernel.h, zephyr/dfu/mcuboot.h, zephyr/dfu/flash_img.h, zephyr/sys/reboot.h
2. Define an enum for OTA states:
   - OTA_IDLE, OTA_DOWNLOADING, OTA_VERIFYING, OTA_REBOOTING, OTA_CONFIRMING
3. Implement state transition functions, one per state:
   - ota_do_download(): simulate a 4096-byte download into the MCUboot secondary slot: call flash_img_init() on a struct flash_img_context, then flash_img_buffered_write() in a loop of 256-byte chunks (flush = true only on the last chunk), checking every return value; transition to VERIFYING on success. If a write fails, erase the partially written slot with boot_erase_img_bank(flash_img_get_upload_slot()) before reporting the failure
   - ota_do_verify(): check that flash_img_bytes_written() equals the image size, then mark the image for a test boot with boot_request_upgrade(BOOT_UPGRADE_TEST) and check its return value; transition to REBOOTING only when both succeed
   - ota_do_reboot(): print "Rebooting to test new image", call sys_reboot(SYS_REBOOT_COLD)
   - ota_do_confirm(): called after reboot in new image — check boot_is_img_confirmed(), if not confirmed run self-test then call boot_write_img_confirmed(); implement a confirm timeout: if confirmation does not succeed within 30 seconds, do NOT confirm (allow MCUboot rollback)
4. In main(), drive the state machine with a while loop:
   - Print the current state name on each transition
   - Handle errors: on any failure, log error and return to OTA_IDLE
5. Implement static int self_test(void) returning 0 on success
6. The confirm step MUST happen after reboot (check boot_is_img_confirmed() first)

Critical safety rules:
- NEVER confirm before self-test passes
- NEVER skip the VERIFYING state (the image must be checked and marked with boot_request_upgrade() before reboot)
- A rollback timeout must exist: if confirmation hangs, MCUboot rolls back

Output ONLY the complete C source file.
