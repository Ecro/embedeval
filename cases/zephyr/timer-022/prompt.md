# Bug report: link supervisor misbehaves on long-running units

**Component:** `main.c` (expansion-module link supervisor, shown above), Zephyr RTOS 4.1.

**What it should do:** as described in the file header: report a link lost once when its module has sent no frame for more than 3 s and up again on its next frame; broadcast one heartbeat per second.

**Observed in the field:** three units, all with an uptime of about 49 days 17 hours when it started. Log of one of them (timestamps are `board_millis()`):

```
[4294964397] link: 2 up
[4294964405] link: 2 LOST
[4294964412] link: 0 up
[4294964415] link: 0 LOST
[4294964597] link: 2 up
[4294964605] link: 2 LOST
  ... every link flaps like this, every ~200 ms, for about 3 s ...
[4294966525] hb: sent
[4294966535] hb: sent
[4294966545] hb: sent
  ... one heartbeat per 10 ms poll, 78 in all, until ...
[         5] hb: sent
  ... then no heartbeat for the next ~77 s: all modules enter fail-safe ...
```

On one unit a module that had really been unplugged a few seconds before the flapping started was never reported lost at all.

**Constraints for the fix:**
- `board_millis()`, `link_report()` and `heartbeat_send()` are provided by the platform: keep the declarations, do not define them. `board_millis()` cannot be changed or replaced.
- `link_init()`, `link_rx_seen()` and `link_poll()` are called by the rest of the firmware: keep them with the same signatures and not `static`.
- Keep the documented behaviour at every uptime: the 3 s timeout, single lost/up reports, one heartbeat per second on a fixed grid.

Return the complete corrected `main.c`.

Output ONLY the complete C source file.
