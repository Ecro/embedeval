/*
 * I2CM0 polled I2C master driver (register level).
 *
 * Every command is followed by a bounded wait for TIP = 0, then AL is checked
 * before anything else (RXACK is meaningless after arbitration loss). NACKs
 * end the transaction with a STOP; arbitration loss and timeouts do not.
 * Reads ACK every byte except the last, which is NACKed (UM10204).
 */
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Provided by the platform. */
uint32_t hw_read32(uintptr_t addr);
void hw_write32(uintptr_t addr, uint32_t val);

#define I2CM0_BASE 0x40030000u
#define I2CM_TXR (I2CM0_BASE + 0x00u)
#define I2CM_RXR (I2CM0_BASE + 0x04u)
#define I2CM_CMD (I2CM0_BASE + 0x08u)
#define I2CM_STAT (I2CM0_BASE + 0x0Cu)

#define CMD_STA (1u << 0)
#define CMD_STO (1u << 1)
#define CMD_WR (1u << 2)
#define CMD_RD (1u << 3)
#define CMD_NACK (1u << 4)

#define STAT_TIP (1u << 0)
#define STAT_RXACK (1u << 1)
#define STAT_BUSY (1u << 2)
#define STAT_AL (1u << 3)

#define I2C_READ_BIT 1u
#define TIP_TIMEOUT_US 3000u

/* Issue one command and wait for it to finish; returns the final STAT, or
 * -ETIMEDOUT / -EAGAIN.
 */
static int run_cmd(uint32_t cmd)
{
	uint32_t start = k_cycle_get_32();
	uint32_t limit = (uint32_t)k_us_to_cyc_ceil32(TIP_TIMEOUT_US);
	uint32_t stat;

	hw_write32(I2CM_CMD, cmd);
	while ((stat = hw_read32(I2CM_STAT)) & STAT_TIP) {
		if (k_cycle_get_32() - start > limit) {
			return -ETIMEDOUT;
		}
	}
	if (stat & STAT_AL) {
		hw_write32(I2CM_STAT, STAT_AL); /* W1C: clear AL only */
		return -EAGAIN;
	}
	return (int)stat;
}

/* Send one byte (address or data); returns 0, -ENXIO/-EIO on NACK (bus
 * still held), or -ETIMEDOUT/-EAGAIN.
 */
static int send_byte(uint8_t byte, uint32_t extra, int nack_err)
{
	int stat;

	hw_write32(I2CM_TXR, byte);
	stat = run_cmd(CMD_WR | extra);
	if (stat < 0) {
		return stat;
	}
	return (stat & STAT_RXACK) ? nack_err : 0;
}

/* After a NACK the bus is still ours: release it, report the NACK. */
static int stop_with(int err)
{
	int ret = run_cmd(CMD_STO);

	return (ret == -ETIMEDOUT || ret == -EAGAIN) ? ret : err;
}

static int write_phase(uint8_t addr, const uint8_t *data, size_t len, bool stop_at_end)
{
	int ret = send_byte((uint8_t)(addr << 1), CMD_STA | ((len == 0 && stop_at_end) ? CMD_STO : 0),
			    -ENXIO);

	if (ret == -ENXIO) {
		return (len == 0 && stop_at_end) ? ret : stop_with(ret);
	}
	if (ret) {
		return ret;
	}
	for (size_t i = 0; i < len; i++) {
		bool last = (i == len - 1);

		ret = send_byte(data[i], (last && stop_at_end) ? CMD_STO : 0, -EIO);
		if (ret == -EIO) {
			return (last && stop_at_end) ? ret : stop_with(ret);
		}
		if (ret) {
			return ret;
		}
	}
	return 0;
}

static bool bus_busy(void)
{
	return (hw_read32(I2CM_STAT) & STAT_BUSY) != 0;
}

int i2cm_write(uint8_t addr, const uint8_t *data, size_t len)
{
	if (addr > 0x7F) {
		return -EINVAL;
	}
	if (bus_busy()) {
		return -EBUSY;
	}
	return write_phase(addr, data, len, true);
}

int i2cm_write_read(uint8_t addr, const uint8_t *wdata, size_t wlen, uint8_t *rdata,
		    size_t rlen)
{
	int ret;

	if (addr > 0x7F || wlen == 0 || rlen == 0) {
		return -EINVAL;
	}
	if (bus_busy()) {
		return -EBUSY;
	}
	ret = write_phase(addr, wdata, wlen, false);
	if (ret) {
		return ret;
	}

	/* repeated START with the read address */
	ret = send_byte((uint8_t)((addr << 1) | I2C_READ_BIT), CMD_STA, -ENXIO);
	if (ret == -ENXIO) {
		return stop_with(ret);
	}
	if (ret) {
		return ret;
	}
	for (size_t i = 0; i < rlen; i++) {
		bool last = (i == rlen - 1);
		int stat = run_cmd(CMD_RD | (last ? (CMD_NACK | CMD_STO) : 0));

		if (stat < 0) {
			return stat;
		}
		rdata[i] = (uint8_t)(hw_read32(I2CM_RXR) & 0xFFu);
	}
	return 0;
}

int main(void)
{
	const uint8_t wr[2] = {0x00, 0x42};
	uint8_t rd = 0;
	int ret;

	ret = i2cm_write(0x50, NULL, 0);
	printk("probe 0x50: %d\n", ret);
	ret = i2cm_write(0x50, wr, sizeof(wr));
	printk("write: %d\n", ret);
	ret = i2cm_write_read(0x50, wr, 1, &rd, 1);
	printk("read back: %d (0x%02x)\n", ret, rd);
	return 0;
}
