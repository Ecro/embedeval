Write a Zephyr RTOS application that downloads an OTA image and verifies its SHA-256 hash before writing it to the MCUboot secondary slot with Zephyr's flash_img API.

Requirements:
1. Include zephyr/kernel.h, zephyr/dfu/mcuboot.h, zephyr/dfu/flash_img.h, psa/crypto.h
2. Define constants:
   - IMAGE_SIZE (4096 bytes)
   - A uint8_t expected_hash[32] array (the pre-known SHA-256 of the image). The simulated image is
     image_buf[i] = (uint8_t)(i & 0xFF) for all 4096 bytes; its SHA-256 is
     c8f5d0341d54d951a71b136e6e2afcb14d11ed8489a7ae126a8fee0df6ecf193
3. Implement static int compute_hash(const uint8_t *data, size_t len, uint8_t *out_hash):
   - Use psa_hash_compute(PSA_ALG_SHA_256, data, len, out_hash, 32, &hash_len)
   - Return 0 on success, negative on error
   - Do NOT implement a custom SHA-256 algorithm — use psa_hash_compute
4. Implement static int verify_hash(const uint8_t *computed, const uint8_t *expected):
   - Compare 32 bytes using memcmp
   - Return 0 if match, -EBADMSG if mismatch
5. In main():
   a. Simulate download: declare uint8_t image_buf[IMAGE_SIZE] and populate it with image_buf[i] = (uint8_t)(i & 0xFF)
   b. Call compute_hash() on image_buf BEFORE any flash write
   c. Call verify_hash() to compare with expected_hash
   d. ONLY IF hash matches: initialise a struct flash_img_context with flash_img_init(), write the image with flash_img_buffered_write(&ctx, image_buf, IMAGE_SIZE, true), then mark it for a test boot with boot_request_upgrade(BOOT_UPGRADE_TEST)
   e. If hash mismatch: print "Hash mismatch - aborting OTA" and return error
   f. If hashing or any flash_img/MCUboot call fails: print the error and return, without calling boot_request_upgrade()
   g. On success print "OTA image written successfully"

Critical ordering rule:
- Hash MUST be computed and verified BEFORE flash_img_init() and any flash_img_buffered_write() call
- Writing to flash before verifying the hash is a security and correctness bug

Output ONLY the complete C source file.
