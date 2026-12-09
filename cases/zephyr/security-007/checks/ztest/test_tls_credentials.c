/* Hidden behaviour tests for security-007 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/net/tls_credentials.h>
#include <string.h>

int load_tls_credentials(void);

#define TAG 42

static char ca[2048], cert[2048], key[2048];
static size_t ca_len = sizeof(ca), cert_len = sizeof(cert), key_len = sizeof(key);

static void *setup(void)
{
	zassert_equal(load_tls_credentials(), 0, "load_tls_credentials() failed");
	return NULL;
}

ZTEST(security_007, test_all_three_under_tag_42)
{
	zassert_equal(tls_credential_get(TAG, TLS_CREDENTIAL_CA_CERTIFICATE, ca, &ca_len),
		      0, "no CA certificate under sec_tag 42");
	zassert_equal(tls_credential_get(TAG, TLS_CREDENTIAL_SERVER_CERTIFICATE, cert,
					 &cert_len),
		      0, "no client (public) certificate under sec_tag 42");
	zassert_equal(tls_credential_get(TAG, TLS_CREDENTIAL_PRIVATE_KEY, key, &key_len), 0,
		      "no private key under sec_tag 42");
}

ZTEST(security_007, test_each_credential_is_the_right_pem)
{
	size_t n;

	n = sizeof(ca);
	zassert_equal(tls_credential_get(TAG, TLS_CREDENTIAL_CA_CERTIFICATE, ca, &n), 0);
	zassert_not_null(strstr(ca, "BEGIN CERTIFICATE"), "CA slot does not hold a certificate");
	n = sizeof(cert);
	zassert_equal(tls_credential_get(TAG, TLS_CREDENTIAL_SERVER_CERTIFICATE, cert, &n), 0);
	zassert_not_null(strstr(cert, "BEGIN CERTIFICATE"),
			 "certificate slot does not hold a certificate");
	n = sizeof(key);
	zassert_equal(tls_credential_get(TAG, TLS_CREDENTIAL_PRIVATE_KEY, key, &n), 0);
	zassert_not_null(strstr(key, "PRIVATE KEY"), "key slot does not hold a private key");
	zassert_true(strcmp(ca, cert) != 0, "CA and client certificate are the same buffer");
}

ZTEST(security_007, test_pem_lengths_include_the_nul)
{
	size_t lens[3] = {sizeof(ca), sizeof(cert), sizeof(key)};
	char *bufs[3] = {ca, cert, key};
	enum tls_credential_type types[3] = {TLS_CREDENTIAL_CA_CERTIFICATE,
					     TLS_CREDENTIAL_SERVER_CERTIFICATE,
					     TLS_CREDENTIAL_PRIVATE_KEY};

	/* mbedTLS parses a PEM credential only if its length counts the
	 * terminating NUL (sizeof, not strlen). */
	for (int i = 0; i < 3; i++) {
		zassert_equal(tls_credential_get(TAG, types[i], bufs[i], &lens[i]), 0);
		zassert_true(lens[i] > 0 && bufs[i][lens[i] - 1] == '\0',
			     "credential %d: PEM length does not include the NUL", i);
	}
}

/* load_tls_credentials() may return 0 only when all three credentials were
 * added. Make exactly one add fail (that credential already exists under
 * tag 42, holding the test's own marker) and require an error back -- unless
 * the submission replaced the marker, i.e. really added its own credential. */
static const char marker[] = "embedeval-marker";

static void delete_all(void)
{
	(void)tls_credential_delete(TAG, TLS_CREDENTIAL_CA_CERTIFICATE);
	(void)tls_credential_delete(TAG, TLS_CREDENTIAL_SERVER_CERTIFICATE);
	(void)tls_credential_delete(TAG, TLS_CREDENTIAL_PRIVATE_KEY);
}

ZTEST(security_007, test_failed_add_is_reported)
{
	enum tls_credential_type types[3] = {TLS_CREDENTIAL_CA_CERTIFICATE,
					     TLS_CREDENTIAL_SERVER_CERTIFICATE,
					     TLS_CREDENTIAL_PRIVATE_KEY};
	static char buf[64];

	for (int i = 0; i < 3; i++) {
		size_t n = sizeof(buf);
		bool still_marker;
		int ret;

		delete_all();
		zassert_equal(tls_credential_add(TAG, types[i], marker, sizeof(marker)), 0);
		ret = load_tls_credentials();
		still_marker = tls_credential_get(TAG, types[i], buf, &n) == 0 &&
			       n == sizeof(marker) && memcmp(buf, marker, n) == 0;
		delete_all();
		zassert_equal(load_tls_credentials(), 0, "reload after cleanup failed");
		if (still_marker) {
			zassert_true(ret < 0,
				     "credential %d could not be added, yet load_tls_credentials() "
				     "returned %d", i, ret);
		}
	}
}

ZTEST_SUITE(security_007, NULL, setup, NULL, NULL, NULL);
