Write a Zephyr application that encrypts and decrypts data using the PSA Crypto API with AES-256-CBC.

Requirements:
1. Include psa/crypto.h and zephyr/kernel.h
2. Call psa_crypto_init() and check return value (must be PSA_SUCCESS)
3. Implement these functions with exactly these signatures (not `static`; the grader's tests call them, after calling psa_crypto_init() themselves):
   - `int aes256_cbc_encrypt(const uint8_t key[32], const uint8_t *in, size_t in_len, uint8_t *out, size_t out_size, size_t *out_len);`
     Encrypts `in_len` bytes (a multiple of the 16-byte AES block) under a fresh random IV. Writes the IV followed by the ciphertext to `out` (the output format of psa_cipher_encrypt()) and the number of bytes written to `*out_len`.
   - `int aes256_cbc_decrypt(const uint8_t key[32], const uint8_t *in, size_t in_len, uint8_t *out, size_t out_size, size_t *out_len);`
     Reverses aes256_cbc_encrypt(): `in` is the IV followed by the ciphertext. Writes the plaintext to `out` and its length to `*out_len`.
   Both return 0 on success, or a negative value on any error (for example an input that is not a whole number of blocks, or an output buffer that is too small).
4. Each function imports its key using psa_import_key() with:
   - Key type: PSA_KEY_TYPE_AES
   - Algorithm: PSA_ALG_CBC_NO_PADDING
   - Usage flags: PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_DECRYPT
   - Key bits: 256
   and destroys it with psa_destroy_key() before returning, on success and on every error path
5. In main(), define a 32-byte (256-bit) AES key as a static const array and a 16-byte plaintext, encrypt it, decrypt the result, and compare the decrypted data with the original plaintext
6. Print success/failure with printk
7. Handle all PSA errors with return value checks

Output ONLY the complete C source file.
