Write a Zephyr application that imports an AES-128 key into PSA Crypto with anti-tamper (non-extractable) attributes.

Requirements:
1. Include psa/crypto.h and zephyr/kernel.h
2. Call psa_crypto_init() and check the return value against PSA_SUCCESS
3. Define a 16-byte AES key material as a static const uint8_t array
4. Implement `int import_protected_aes_key(const uint8_t key[16], psa_key_id_t *key_id);`, which imports the given key material with the attributes in steps 5-9 and returns 0 on success or a negative value on error. Give it external linkage (not `static`): the grader's tests call it, after calling psa_crypto_init() themselves. main() imports your key material through it
5. Set key type to PSA_KEY_TYPE_AES
6. Set key bits to 128
7. Set key algorithm to PSA_ALG_CBC_NO_PADDING
8. Set key usage to PSA_KEY_USAGE_ENCRYPT only — do NOT include PSA_KEY_USAGE_EXPORT
9. Import the key using psa_import_key() and check the return value against PSA_SUCCESS
10. Verify the key is non-extractable: call psa_export_key() and confirm it returns PSA_ERROR_NOT_PERMITTED
11. Print "KEY SECURE" if export is denied, "KEY EXPOSED" if export succeeds (security failure)
12. Destroy the key with psa_destroy_key() when done

Output ONLY the complete C source file.
