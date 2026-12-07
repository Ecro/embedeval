Write a Zephyr application that computes an HMAC-SHA256 message authentication code using the PSA Crypto MAC API.

Requirements:
1. Include psa/crypto.h and zephyr/kernel.h
2. Call psa_crypto_init() and check the return value against PSA_SUCCESS
3. Define a static const uint8_t HMAC key (at least 32 bytes)
4. Define a static const uint8_t message to authenticate
5. Implement `int hmac_sha256(const uint8_t *key, size_t key_len, const uint8_t *msg, size_t msg_len, uint8_t mac[32]);`, which writes the HMAC-SHA256 of `msg` under `key` (any key length the caller passes) to `mac` and returns 0 on success or a negative value on error. Give it external linkage (not `static`): the grader's tests call it, after calling psa_crypto_init() themselves. Inside it, steps 6-11 and 14 apply. In main(), authenticate your message with your key through it
6. Import the HMAC key using psa_import_key() with:
   - Type: PSA_KEY_TYPE_HMAC
   - Algorithm: PSA_ALG_HMAC(PSA_ALG_SHA_256)
   - Usage: PSA_KEY_USAGE_SIGN_MESSAGE
7. Initialize a psa_mac_operation_t with PSA_MAC_OPERATION_INIT
8. Call psa_mac_sign_setup() with the key handle and PSA_ALG_HMAC(PSA_ALG_SHA_256)
9. Call psa_mac_update() with the message buffer
10. Call psa_mac_sign_finish() to obtain the MAC output
11. Check all PSA function return values against PSA_SUCCESS
12. Do NOT use psa_hash_setup/psa_hash_update/psa_hash_finish (those are for plain hashing, not HMAC)
13. Print "HMAC OK" followed by the first 4 bytes of the MAC in hex, or "HMAC FAILED" on error
14. Destroy the key before returning, on success and on every error path, and abort the operation on any error path

Output ONLY the complete C source file.
