Write a Linux userspace C program, `rtde_monitor`, that a cobot cell controller uses to stream joint state from a Universal Robots e-Series controller over RTDE (Real-Time Data Exchange), protocol version 2. Only libc and POSIX sockets are available — no UR client libraries.

Usage: `rtde_monitor <host> [port]` (default port: the controller's RTDE port).

Requirements:
1. Connect over TCP and negotiate RTDE protocol version 2. Abort with a non-zero exit status if the controller refuses.
2. Set up one output recipe with exactly these variables, in this order: `timestamp,actual_q,safety_mode`, at 500 Hz. Verify the controller accepted the recipe and reports the variable types you expect before starting the stream.
3. Start the data stream and process exactly the first 200 data packages. Keep the latest timestamp, the six joint positions and the safety mode.
4. The link is a plain TCP stream: packages can arrive split across reads or several in one read, and the controller may send text messages (warnings, errors) between data packages at any time. None of this may corrupt the stream decoding or the package count.
5. After the 200th data package, pause the stream, wait for the controller to confirm the pause, then close the connection.
6. A controller that drops the connection must result in an error message and a non-zero exit status, never a silent crash.
7. On success print exactly these four lines to stdout and exit 0 (joint positions in radians):

```
received 200 data packages
last timestamp <seconds, 3 decimals>
last actual_q <q0> <q1> <q2> <q3> <q4> <q5>   (each with 4 decimals)
last safety_mode <integer>
```

Output ONLY the complete C source file.
