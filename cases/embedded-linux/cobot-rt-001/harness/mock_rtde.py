#!/usr/bin/env python3
"""Mock UR controller RTDE server (protocol v2) for cobot-rt-001.

Checks the client's handshake (protocol version, output recipe, start), then
streams data packages the way a busy TCP link delivers them: packets split
across segments, several packets coalesced into one segment, and a text
message interleaved with the data. Streams until the client pauses.

Prints MOCK lines that run.sh / expected_output.txt match on. Exit 0 only if
the client followed the protocol.
"""

import random
import socket
import struct
import sys

VERSION, SETUP_OUTPUTS, START, PAUSE, DATA, TEXT = b"V", b"O", b"S", b"P", b"U", b"M"
EXPECTED_VARS = "timestamp,actual_q,safety_mode"
RECIPE_ID = 1
MAX_PACKAGES = 2000


def fail(msg: str) -> None:
    print(f"MOCK FAIL {msg}", flush=True)
    sys.exit(1)


def packet(ptype: bytes, payload: bytes = b"") -> bytes:
    return struct.pack(">HB", 3 + len(payload), ptype[0]) + payload


def recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            fail("client closed the connection mid-packet")
        buf += chunk
    return buf


def recv_packet(conn: socket.socket) -> tuple[bytes, bytes]:
    size, ptype = struct.unpack(">HB", recv_exact(conn, 3))
    if size < 3:
        fail(f"bad packet size {size}")
    return bytes([ptype]), recv_exact(conn, size - 3)


def data_package(k: int) -> bytes:
    timestamp = 10.0 + 0.002 * k
    q = [0.1 * (j + 1) + 0.001 * k for j in range(6)]
    safety_mode = 1
    payload = struct.pack(">B", RECIPE_ID) + struct.pack(">d", timestamp)
    payload += struct.pack(">6d", *q) + struct.pack(">i", safety_mode)
    return packet(DATA, payload)


def text_message(msg: str, source: str) -> bytes:
    m, s = msg.encode(), source.encode()
    payload = struct.pack(">B", len(m)) + m + struct.pack(">B", len(s)) + s
    payload += struct.pack(">B", 1)  # warning level
    return packet(TEXT, payload)


def main() -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    srv.settimeout(20)
    port = srv.getsockname()[1]
    print(f"MOCK LISTENING {port}", flush=True)
    with open("mock.port", "w", encoding="utf-8") as f:
        f.write(str(port))

    conn, _ = srv.accept()
    conn.settimeout(20)

    ptype, payload = recv_packet(conn)
    if ptype != VERSION or len(payload) != 2:
        fail(f"expected protocol version request first, got {ptype!r}")
    (version,) = struct.unpack(">H", payload)
    print(f"MOCK protocol_version {version}", flush=True)
    accepted = version == 2
    conn.sendall(packet(VERSION, struct.pack(">B", 1 if accepted else 0)))
    if not accepted:
        fail("client did not request protocol version 2")

    ptype, payload = recv_packet(conn)
    if ptype != SETUP_OUTPUTS or len(payload) < 8:
        fail(f"expected output recipe setup, got {ptype!r}")
    (frequency,) = struct.unpack(">d", payload[:8])
    variables = payload[8:].decode(errors="replace")
    print(f"MOCK outputs {frequency:g} {variables}", flush=True)
    if not 1.0 <= frequency <= 500.0:
        # v1-style setup (no frequency field) lands here: the variable names
        # are read as a double, as on a real controller
        conn.sendall(packet(SETUP_OUTPUTS, struct.pack(">B", 0)))
        fail(f"output frequency {frequency!r} outside 1..500 Hz")
    if variables != EXPECTED_VARS:
        conn.sendall(packet(SETUP_OUTPUTS, struct.pack(">B", 0) + b"NOT_FOUND"))
        fail(f"unexpected output recipe {variables!r}")
    types = b"DOUBLE,VECTOR6D,INT32"
    conn.sendall(packet(SETUP_OUTPUTS, struct.pack(">B", RECIPE_ID) + types))

    ptype, payload = recv_packet(conn)
    if ptype != START:
        fail(f"expected start, got {ptype!r}")
    print("MOCK start", flush=True)
    conn.sendall(packet(START, struct.pack(">B", 1)))

    rng = random.Random(30004)
    stream = bytearray()
    boundaries = {0}
    for k in range(1, MAX_PACKAGES + 1):
        stream += data_package(k)
        boundaries.add(len(stream))
        if k == 50:
            stream += text_message("joint 3 temperature high", "jointTemp")
            boundaries.add(len(stream))
    # Deliver in odd-sized segments so packet and segment boundaries never align
    conn.setblocking(False)
    pos = 0
    paused = False
    inbox = bytearray()
    while not paused:
        if pos < len(stream):
            seg = rng.choice((1, 2, 7, 40, 97, 160, 300))
            try:
                sent = conn.send(bytes(stream[pos : pos + seg]))
                pos += sent
            except BlockingIOError:
                pass
        try:
            chunk = conn.recv(4096)
            if not chunk:
                fail("client closed without pausing the stream")
            inbox += chunk
        except BlockingIOError:
            if pos >= len(stream):
                conn.settimeout(5)
                try:
                    chunk = conn.recv(4096)
                except TimeoutError:
                    fail("client never paused the stream")
                if not chunk:
                    fail("client closed without pausing the stream")
                inbox += chunk
                conn.setblocking(False)
        while len(inbox) >= 3:
            size, ptype = struct.unpack(">HB", inbox[:3])
            if len(inbox) < size:
                break
            del inbox[:size]
            if bytes([ptype]) == PAUSE:
                paused = True
            else:
                fail(f"unexpected packet {bytes([ptype])!r} during streaming")

    # A real controller never cuts a package short: finish the one in flight
    conn.setblocking(True)
    while pos not in boundaries:
        nxt = min(b for b in boundaries if b > pos)
        conn.sendall(bytes(stream[pos:nxt]))
        pos = nxt
    print("MOCK pause", flush=True)
    conn.sendall(packet(PAUSE, struct.pack(">B", 1)))
    conn.settimeout(5)
    try:
        rest = conn.recv(1)
    except TimeoutError:
        rest = b"timeout"
    if rest:
        fail("client did not close the connection after the pause was confirmed")
    print("MOCK closed", flush=True)


if __name__ == "__main__":
    main()
