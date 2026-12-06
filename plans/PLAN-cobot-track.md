# PLAN: Collaborative-robot (cobot) test track

**Status:** prototype (4 public cases) — 2026-12-06
**Category:** `cobot` (single category; sub-track in tags: `track-joint-firmware`, `track-host-rt`, `track-ros2`)

## Why this shape

Requested: robotics cases based on what cobot vendors (Universal Robots, FANUC, Doosan Robotics) actually use.

What is public, and therefore testable:

| Vendor | Public external interfaces | ROS 2 |
|--------|---------------------------|-------|
| Universal Robots | RTDE (TCP 30004, up to 500 Hz, big-endian packets, protocol v2 recipes), URScript, open-source `ur_client_library` | `ur_robot_driver` (ros2_control) |
| Doosan Robotics | DRFL C++ API, real-time external control | `doosan-robot2` (`dsr_hardware2` ros2_control plugin over DRFL) |
| FANUC | RMI (JSON over TCP), Modbus TCP via HMI option | `fanuc_driver` (GitHub, CRX series) |

Joint-drive firmware is proprietary at all three, so the track tests the layers
around it with vendor-neutral cases:

- **A. Joint-module firmware (Zephyr, `native_sim`)** — what runs in a cobot
  joint: CiA 402 drive state machine, servo loops, fieldbus handling, safety
  stops.
- **B. Real-time host side (`linux_rt`)** — the cell/edge controller talking to
  the robot controller: RTDE clients, 1 kHz cyclic loops, EtherCAT masters.
- **C. ROS 2 (`ros2_jazzy`)** — `ros2_control` hardware interfaces, the
  integration point all three vendors ship.

Vendor SDK calls (DRFL, `ur_client_library`) are deliberately not required:
they would mostly test API recall, and DRFL licensing for redistribution in a
public benchmark is unclear.

## Infrastructure added

- `src/embedeval/container_build.py`: L1/L2 for cases that ship
  `harness/build.sh` (+ optional `harness/run.sh`), run in a per-platform image
  with `--network none` and the timeout inside the container. Wired into
  `evaluator.evaluate()` / `_run_compile_gate()` / `_run_layer()`.
- Zephyr runtime harness: `harness/` sources are copied into the build dir
  (`_prepare_build_dir`, `scripts/verify_references_build.py`), so a case can
  link a test `main()` against the generated module.
- `Dockerfile.linux-rt` → `embedeval-linux-rt:latest`, `Dockerfile.ros2` →
  `embedeval-ros2-jazzy:latest`.
- Side fix: `tests/test_negatives.py` globbed `cases/*/checks/negatives.py`,
  which matched nothing after the SDK-bucket migration, so the suite ran 0
  mutations. It now walks `cases/<sdk>/<id>/` (670 existing mutations run and
  pass).

## Prototype cases

| Case | Track | What the L2 harness checks |
|------|-------|----------------------------|
| cobot-joint-001 | A | CiA 402 transitions, statusword encoding, edge-triggered fault reset, brake engaged whenever torque is off |
| cobot-joint-002 | A | Closed loop vs simulated joint: gravity hold, velocity/torque limits, no overshoot after the joint was blocked (windup), encoder NaN handling |
| cobot-rt-001 | B | RTDE v2 against a mock controller that fragments/coalesces TCP segments and interleaves a text message; recipe, frequency, endianness, pause handshake |
| cobot-ros2-001 | C | Plugin loaded through the real `ResourceManager`: description validation, no connect before configure, bumpless activation, per-cycle rate limit, NaN commands, protective stop, error reporting, cleanup/reconfigure |

Each reference passes L0–L4. Runtime mutants (listed in each
`checks/negatives.py` docstring) were verified to fail L2.

Verification environment used when authoring (cloud session, no Docker
registry access): Zephyr v4.1.0 `native_sim` with host gcc (local build mode),
gcc 13 + python 3 for `linux_rt`, and ROS 2 Jazzy from RoboStack
(`hardware_interface` 4.49.0) for `ros2_jazzy`. The Docker images themselves
were not built there.

## Verify on the benchmark host

```bash
docker build -f Dockerfile.linux-rt -t embedeval-linux-rt:latest .
docker build -f Dockerfile.ros2 -t embedeval-ros2-jazzy:latest .
EMBEDEVAL_ENABLE_BUILD=docker uv run embedeval validate --cases cases/ --category cobot
```

Expected: 4 passed. If `cobot-ros2-001` fails L1/L2 on the apt Jazzy
`hardware_interface`, check the harness (`harness/test/rm_harness.cpp`) first:
it uses the `ResourceManager(urdf, clock, logger, activate_all, update_rate)`
constructor and `get_value()`/`set_value()` on loaned interfaces.

## Next cases (not started)

- A: CAN-FD joint command/feedback frames with timeout → safe stop
  (Zephyr CAN loopback on `native_sim`); collision detection from torque
  residual; STO + brake sequencing on heartbeat loss.
- B: SOEM EtherCAT master 1 kHz CiA 402 PDO loop (`SCHED_FIFO`, `mlockall`,
  `clock_nanosleep(TIMER_ABSTIME)`; compile-only unless a virtual slave is
  added); 1 kHz UDP servo streaming with packet-loss handling.
- C: hardware interface with joint limits / velocity interfaces; async
  components.
- Private held-out variants for each sub-track.
