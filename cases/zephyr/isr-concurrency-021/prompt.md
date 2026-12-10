# Bug report: accelerometer stream stops and never recovers

**Component:** `main.c` (accelerometer streaming, shown above), Zephyr RTOS 4.1.

**What it should do:** the accelerometer samples at 1 kHz into its 32-entry FIFO. The firmware reads the FIFO whenever the watermark interrupt fires and hands every sample, converted to milli-g and numbered by `seq`, to `accel_publish()` in order. The hardware behaviour of INT1 and the GPIO configuration are as described in the file header; they cannot be changed.

**Observed in the field:** units run fine for hours, then the stream stops and only a reset brings it back. On units that log heavily to flash it happens within minutes. On a stopped unit:

```
[03:12:44.118] accel: seq=11706210 x=-12 y=988 z=40
[03:12:44.119] accel: seq=11706211 x=-10 y=990 z=38
[03:12:44.131] flashlog: sector 0x3e000 erased (11.6 ms)
            ... no further accel output ...
(gdb) info threads   -> accel_reader blocked in k_sem_take(&int1_sem, K_FOREVER)
(gdb) p pop_errors   -> 0
scope: INT1 permanently high
sensor FIFO_STATUS: level = 32 (full), overrun bit set
```

A bus trace around the last published sample shows one sample read that took ~12 ms because the flash logger held the shared SPI bus; reads normally take ~100 us. Such delays of up to 20 ms are expected while the logger works and the 32-entry FIFO has room for them: the stream must survive them without losing, duplicating or reordering samples.

**Constraints for the fix:**
- The board-support functions declared in `main.c` (`accel_fifo_level`, `accel_fifo_pop`, `accel_set_watermark`, `accel_int1_enable`, `accel_publish`) are provided by the platform: keep the declarations, do not define them.
- `accel_int1_isr()` is called by the GPIO driver in interrupt context on each rising edge of INT1: keep it, with the same signature, and not `static`.
- Keep everything else the file does: `main()` programs the watermark and enables INT1; samples are published in FIFO order with the same conversion and `seq` numbering (`struct accel_mg` unchanged).

Return the complete corrected `main.c`.

Output ONLY the complete C source file.
