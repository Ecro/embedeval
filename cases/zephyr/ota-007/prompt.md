Write a Zephyr RTOS application that downloads an OTA image into the MCUboot secondary slot with Zephyr's flash_img API and reports download progress as a percentage.

Requirements:
1. Include zephyr/kernel.h, zephyr/dfu/flash_img.h, zephyr/dfu/mcuboot.h
2. Define constants:
   - CHUNK_SIZE 256
   - TOTAL_IMAGE_SIZE (must be a non-zero compile-time constant, e.g. 65536)
3. Implement static void report_progress(size_t received, size_t total):
   - If total == 0, print "Progress: unknown (total size not set)" and return
   - Otherwise compute: uint8_t pct = (uint8_t)((received * 100U) / total)
   - Print "OTA progress: %u%%" with the percentage
4. Implement static int ota_download(void):
   - Initialise a struct flash_img_context with flash_img_init() and check the return value
   - Loop over chunks: declare uint8_t chunk[CHUNK_SIZE] and write it each iteration with flash_img_buffered_write(&ctx, chunk, CHUNK_SIZE, flush), where flush is true only for the last chunk
   - Track size_t bytes_received, increment by CHUNK_SIZE each iteration
   - Call report_progress(bytes_received, TOTAL_IMAGE_SIZE) after each write
   - On a write failure: print the error, erase the partially written slot with boot_erase_img_bank(flash_img_get_upload_slot()), and return the error
   - After all chunks are written, mark the image for a test boot with boot_request_upgrade(BOOT_UPGRADE_TEST); return its error if it fails, otherwise return 0
5. In main(): call ota_download(); print "OTA download complete" on success, or the error code on failure

Safety rules:
- TOTAL_IMAGE_SIZE must be known BEFORE the download loop starts — not computed after
- Division-by-zero: the total == 0 guard in report_progress is mandatory
- bytes_received must be a size_t (not uint8_t or uint16_t) to avoid overflow on large images

Output ONLY the complete C source file.
