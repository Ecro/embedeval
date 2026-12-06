/*
 * RTDE monitor for a Universal Robots controller (RTDE protocol v2).
 *
 * Negotiates protocol version 2, subscribes to timestamp, actual_q and
 * safety_mode at 500 Hz, reads the first 200 data packages, pauses the
 * stream, waits for the confirmation and prints a summary.
 *
 * usage: rtde_monitor <host> [port]
 */
#include <arpa/inet.h>
#include <endian.h>
#include <errno.h>
#include <netdb.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>

#define RTDE_PORT_DEFAULT          "30004"
#define RTDE_PROTOCOL_VERSION      2
#define RTDE_REQUEST_PROTOCOL_VERSION 'V'
#define RTDE_TEXT_MESSAGE          'M'
#define RTDE_DATA_PACKAGE          'U'
#define RTDE_CONTROL_PACKAGE_SETUP_OUTPUTS 'O'
#define RTDE_CONTROL_PACKAGE_START 'S'
#define RTDE_CONTROL_PACKAGE_PAUSE 'P'

#define OUTPUT_FREQUENCY_HZ 500.0
#define OUTPUT_VARIABLES    "timestamp,actual_q,safety_mode"
#define OUTPUT_TYPES        "DOUBLE,VECTOR6D,INT32"
#define PACKAGES_TO_READ    200
#define HEADER_SIZE         3
#define MAX_PACKET          65535

struct sample {
	double timestamp;
	double q[6];
	int32_t safety_mode;
};

static int read_exact(int fd, uint8_t *buf, size_t len)
{
	size_t got = 0;

	while (got < len) {
		ssize_t n = recv(fd, buf + got, len - got, 0);

		if (n == 0) {
			fprintf(stderr, "controller closed the connection\n");
			return -1;
		}
		if (n < 0) {
			if (errno == EINTR) {
				continue;
			}
			perror("recv");
			return -1;
		}
		got += (size_t)n;
	}
	return 0;
}

static int write_all(int fd, const uint8_t *buf, size_t len)
{
	size_t sent = 0;

	while (sent < len) {
		ssize_t n = send(fd, buf + sent, len - sent, MSG_NOSIGNAL);

		if (n < 0) {
			if (errno == EINTR) {
				continue;
			}
			perror("send");
			return -1;
		}
		sent += (size_t)n;
	}
	return 0;
}

static int send_packet(int fd, uint8_t type, const void *payload, size_t len)
{
	uint8_t buf[MAX_PACKET];
	uint16_t size = (uint16_t)(HEADER_SIZE + len);

	if (len > MAX_PACKET - HEADER_SIZE) {
		return -1;
	}
	uint16_t be_size = htobe16(size);

	memcpy(buf, &be_size, sizeof(be_size));
	buf[2] = type;
	if (len > 0) {
		memcpy(buf + HEADER_SIZE, payload, len);
	}
	return write_all(fd, buf, size);
}

/* Reads one whole packet; returns payload length or -1. */
static int recv_packet(int fd, uint8_t *type, uint8_t *payload)
{
	uint8_t hdr[HEADER_SIZE];
	uint16_t be_size;

	if (read_exact(fd, hdr, sizeof(hdr)) < 0) {
		return -1;
	}
	memcpy(&be_size, hdr, sizeof(be_size));
	uint16_t size = be16toh(be_size);

	if (size < HEADER_SIZE) {
		fprintf(stderr, "malformed packet size %u\n", size);
		return -1;
	}
	*type = hdr[2];
	if (read_exact(fd, payload, size - HEADER_SIZE) < 0) {
		return -1;
	}
	return size - HEADER_SIZE;
}

/* Waits for a reply of the given type, skipping controller text messages. */
static int recv_reply(int fd, uint8_t want, uint8_t *payload)
{
	for (;;) {
		uint8_t type;
		int len = recv_packet(fd, &type, payload);

		if (len < 0) {
			return -1;
		}
		if (type == want) {
			return len;
		}
		if (type != RTDE_TEXT_MESSAGE && type != RTDE_DATA_PACKAGE) {
			fprintf(stderr, "ignoring unexpected packet '%c'\n", type);
		}
	}
}

static double get_be_double(const uint8_t *p)
{
	uint64_t raw;
	double value;

	memcpy(&raw, p, sizeof(raw));
	raw = be64toh(raw);
	memcpy(&value, &raw, sizeof(value));
	return value;
}

static int32_t get_be_int32(const uint8_t *p)
{
	uint32_t raw;

	memcpy(&raw, p, sizeof(raw));
	return (int32_t)be32toh(raw);
}

static void put_be_double(uint8_t *p, double value)
{
	uint64_t raw;

	memcpy(&raw, &value, sizeof(raw));
	raw = htobe64(raw);
	memcpy(p, &raw, sizeof(raw));
}

static int connect_to(const char *host, const char *port)
{
	struct addrinfo hints = {0};
	struct addrinfo *res;
	struct addrinfo *ai;
	int fd = -1;

	hints.ai_family = AF_UNSPEC;
	hints.ai_socktype = SOCK_STREAM;
	int rc = getaddrinfo(host, port, &hints, &res);

	if (rc != 0) {
		fprintf(stderr, "getaddrinfo: %s\n", gai_strerror(rc));
		return -1;
	}
	for (ai = res; ai != NULL; ai = ai->ai_next) {
		fd = socket(ai->ai_family, ai->ai_socktype, ai->ai_protocol);
		if (fd < 0) {
			continue;
		}
		if (connect(fd, ai->ai_addr, ai->ai_addrlen) == 0) {
			break;
		}
		close(fd);
		fd = -1;
	}
	freeaddrinfo(res);
	if (fd < 0) {
		fprintf(stderr, "cannot connect to %s:%s\n", host, port);
	}
	return fd;
}

static int handshake(int fd, uint8_t *recipe_id, uint8_t *buf)
{
	uint16_t version = htobe16(RTDE_PROTOCOL_VERSION);
	int len;

	if (send_packet(fd, RTDE_REQUEST_PROTOCOL_VERSION, &version, sizeof(version)) < 0) {
		return -1;
	}
	len = recv_reply(fd, RTDE_REQUEST_PROTOCOL_VERSION, buf);
	if (len < 1 || buf[0] != 1) {
		fprintf(stderr, "controller rejected RTDE protocol version 2\n");
		return -1;
	}

	uint8_t setup[8 + sizeof(OUTPUT_VARIABLES) - 1];

	put_be_double(setup, OUTPUT_FREQUENCY_HZ);
	memcpy(setup + 8, OUTPUT_VARIABLES, sizeof(OUTPUT_VARIABLES) - 1);
	if (send_packet(fd, RTDE_CONTROL_PACKAGE_SETUP_OUTPUTS, setup, sizeof(setup)) < 0) {
		return -1;
	}
	len = recv_reply(fd, RTDE_CONTROL_PACKAGE_SETUP_OUTPUTS, buf);
	if (len < 1 || buf[0] == 0) {
		fprintf(stderr, "output recipe rejected\n");
		return -1;
	}
	*recipe_id = buf[0];
	if ((size_t)(len - 1) != strlen(OUTPUT_TYPES) ||
	    memcmp(buf + 1, OUTPUT_TYPES, strlen(OUTPUT_TYPES)) != 0) {
		fprintf(stderr, "unexpected output types %.*s\n", len - 1, (char *)buf + 1);
		return -1;
	}

	if (send_packet(fd, RTDE_CONTROL_PACKAGE_START, NULL, 0) < 0) {
		return -1;
	}
	len = recv_reply(fd, RTDE_CONTROL_PACKAGE_START, buf);
	if (len < 1 || buf[0] != 1) {
		fprintf(stderr, "controller refused to start the stream\n");
		return -1;
	}
	return 0;
}

int main(int argc, char **argv)
{
	static uint8_t buf[MAX_PACKET];
	const char *host = argc > 1 ? argv[1] : "127.0.0.1";
	const char *port = argc > 2 ? argv[2] : RTDE_PORT_DEFAULT;
	struct sample last = {0};
	uint8_t recipe_id = 0;
	int received = 0;
	int fd = connect_to(host, port);

	if (fd < 0) {
		return EXIT_FAILURE;
	}
	if (handshake(fd, &recipe_id, buf) < 0) {
		close(fd);
		return EXIT_FAILURE;
	}

	/* 1 recipe id + timestamp + 6 joint positions + safety mode */
	const int data_len = 1 + 8 + 6 * 8 + 4;

	while (received < PACKAGES_TO_READ) {
		uint8_t type;
		int len = recv_packet(fd, &type, buf);

		if (len < 0) {
			close(fd);
			return EXIT_FAILURE;
		}
		if (type == RTDE_TEXT_MESSAGE) {
			continue;
		}
		if (type != RTDE_DATA_PACKAGE) {
			continue;
		}
		if (len != data_len || buf[0] != recipe_id) {
			fprintf(stderr, "unexpected data package (len %d, recipe %u)\n", len,
				buf[0]);
			close(fd);
			return EXIT_FAILURE;
		}
		last.timestamp = get_be_double(buf + 1);
		for (int j = 0; j < 6; j++) {
			last.q[j] = get_be_double(buf + 9 + 8 * j);
		}
		last.safety_mode = get_be_int32(buf + 57);
		received++;
	}

	if (send_packet(fd, RTDE_CONTROL_PACKAGE_PAUSE, NULL, 0) < 0 ||
	    recv_reply(fd, RTDE_CONTROL_PACKAGE_PAUSE, buf) < 1 || buf[0] != 1) {
		fprintf(stderr, "pause was not confirmed\n");
		close(fd);
		return EXIT_FAILURE;
	}
	close(fd);

	printf("received %d data packages\n", received);
	printf("last timestamp %.3f\n", last.timestamp);
	printf("last actual_q %.4f %.4f %.4f %.4f %.4f %.4f\n", last.q[0], last.q[1],
	       last.q[2], last.q[3], last.q[4], last.q[5]);
	printf("last safety_mode %d\n", last.safety_mode);
	return EXIT_SUCCESS;
}
