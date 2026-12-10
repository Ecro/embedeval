Write a Zephyr RTOS application that receives firmware chunks and writes them to the MCUboot secondary slot using Zephyr's flash_img API.

Requirements:
1. Include zephyr/kernel.h, zephyr/dfu/mcuboot.h, zephyr/dfu/flash_img.h, zephyr/sys/reboot.h
2. Define a simulated chunk buffer: static uint8_t chunk[256] and a total firmware size of 4096 bytes
3. In main(), implement the DFU write sequence:
   a. Declare a struct flash_img_context, call flash_img_init() on it and check the return value
   b. Loop: write each chunk with flash_img_buffered_write(&ctx, chunk, sizeof(chunk), flush), passing flush = true only for the last chunk, and check each return value
   c. After all chunks, mark the image for a test boot with boot_request_upgrade(BOOT_UPGRADE_TEST) and check the return value
   d. Print "DFU complete, resetting" then call sys_reboot(SYS_REBOOT_COLD)
4. If flash_img_init() fails: print the error and return
5. If a chunk write or boot_request_upgrade() fails: abort the update by erasing the partially written slot with boot_erase_img_bank(flash_img_get_upload_slot()), print the error, and return
6. Print progress: "Writing chunk %d/%d" for each chunk

The correct sequence is: init → write chunks (flush on the last) → request upgrade → reboot.
Writing before init, never flushing the last chunk, requesting the upgrade after a failed write,
and leaving a partial image behind are common mistakes.

Output ONLY the complete C source file.
