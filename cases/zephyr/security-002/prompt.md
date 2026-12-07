Write a Zephyr application that computes a SHA-256 hash of a known message using the PSA Crypto API and verifies it matches the expected digest.

Requirements:
1. Include psa/crypto.h and zephyr/kernel.h
2. Call psa_crypto_init() and check the return value against PSA_SUCCESS
3. Define a const char array named `message` holding a text message (e.g. "Hello Zephyr")
4. Define a const uint8_t array named `expected_hash` containing the correct 32-byte SHA-256 digest of your message text (the characters only, without the terminating NUL)
5. Implement `int sha256_compute(const uint8_t *data, size_t len, uint8_t digest[32]);`, which computes the SHA-256 digest of `len` bytes using psa_hash_compute() with PSA_ALG_SHA_256 and returns 0 on success or a negative value on error
6. In main(), hash the message text with sha256_compute() into a 32-byte output buffer
7. Compare the computed hash against the expected_hash using memcmp
8. Print success ("SHA-256 OK") or failure ("SHA-256 FAILED") with printk
9. Check all PSA API return values against PSA_SUCCESS

Give `message`, `expected_hash` and `sha256_compute` external linkage (not `static`): the grader's tests use them, after calling psa_crypto_init() themselves.

Output ONLY the complete C source file.
