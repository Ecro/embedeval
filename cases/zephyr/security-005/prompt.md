Write a Zephyr application that stores and retrieves a secret using the PSA Protected Storage API (TF-M).

Requirements:
1. Include psa/protected_storage.h, psa/crypto.h, and zephyr/kernel.h
2. Call psa_crypto_init() and check the return value against PSA_SUCCESS
3. Define a non-zero UID (e.g. 42U) — UID 0 is reserved and must NOT be used
4. Define a static const secret buffer (e.g. "TopSecret\0", 10 bytes)
5. Implement these functions with exactly these signatures (not `static`; the grader's tests call them, after calling psa_crypto_init() themselves):
   - `int secret_store(psa_storage_uid_t uid, const uint8_t *data, size_t len);` stores `len` bytes under `uid` using psa_ps_set(uid, len, data, PSA_STORAGE_FLAG_NONE). Returns 0 on success or a negative value on error
   - `int secret_load(psa_storage_uid_t uid, uint8_t *buf, size_t buf_size, size_t *out_len);` reads the data stored under `uid` using psa_ps_get(uid, 0, ...) into `buf` and its length into `*out_len`. Returns 0 on success or a negative value on error (including when nothing is stored under `uid`)
6. Check the psa_ps_set and psa_ps_get return values against PSA_SUCCESS
7. In main(), store the secret under your UID with secret_store(), read it back into a buffer of the same size with secret_load()
8. Verify the retrieved length and data match the original (memcmp)
9. Print "PS OK" if match, "PS FAILED" otherwise
10. Check all return values against PSA_SUCCESS

Output ONLY the complete C source file.
