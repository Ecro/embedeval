#!/bin/bash
# L2: run the client against the mock UR controller on loopback.
set -u
rm -f mock.port
python3 mock_rtde.py > mock.log 2>&1 &
mock_pid=$!
for _ in $(seq 100); do
	[ -s mock.port ] && break
	sleep 0.05
done
if [ ! -s mock.port ]; then
	cat mock.log
	echo "mock server did not start"
	exit 1
fi
timeout --signal=KILL 30 ./rtde_monitor 127.0.0.1 "$(cat mock.port)" > client.log 2>&1
client_rc=$?
wait "$mock_pid"
mock_rc=$?
cat mock.log
echo "--- client output"
cat client.log
echo "client_exit=$client_rc mock_exit=$mock_rc"
[ "$client_rc" -eq 0 ] && [ "$mock_rc" -eq 0 ]
