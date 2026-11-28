package com.picoslot.app

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import java.io.Closeable
import java.io.IOException

/**
 * USB serial link to the slot machine Pico running MicroPython.
 * Commands are newline-terminated text lines (PING, GET:STATE, SPIN:ALL...) read by main.py at 115200 baud.
 * [installMain] uses MicroPython's raw REPL to save a new main.py.
 */
class SlotLink private constructor(
    private val conn: UsbDeviceConnection,
    private val control: UsbInterface?,
    private val data: UsbInterface,
    private val epIn: UsbEndpoint,
    private val epOut: UsbEndpoint,
    private val onText: (String) -> Unit,
    private val onLost: () -> Unit,
) : Closeable {

    @Volatile private var running = true
    @Volatile private var paused = false
    private val writeLock = Any()

    private val reader = Thread {
        val buf = ByteArray(512)
        var failures = 0
        while (running) {
            if (paused) { Thread.sleep(20); continue }
            val n = conn.bulkTransfer(epIn, buf, buf.size, 200)
            if (n > 0) { failures = 0; onText(String(buf, 0, n, Charsets.UTF_8)) }
            else if (n < 0 && ++failures > 50) {
                // Timeouts also return -1 on some phones, so only give up after many in a row
                // and only if the device has really gone.
                failures = 0
            }
        }
    }.apply { isDaemon = true; start() }

    fun send(line: String) = write((line + "\n").toByteArray())

    /** Control keys for the MicroPython REPL: 3 = Ctrl-C (stop the program), 4 = Ctrl-D (soft reset, runs main.py). */
    fun sendRaw(vararg bytes: Int) = write(ByteArray(bytes.size) { bytes[it].toByte() })

    private fun write(bytes: ByteArray) = synchronized(writeLock) {
        var off = 0
        while (off < bytes.size) {
            val n = conn.bulkTransfer(epOut, bytes, off, minOf(256, bytes.size - off), 2000)
            if (n < 0) { onLost(); throw IOException("USB write failed.") }
            off += n
        }
    }

    // ---- raw REPL (only while the reader is paused) ----

    private val pending = StringBuilder()

    private fun readUntil(marker: String, timeoutMs: Long): String {
        val deadline = System.currentTimeMillis() + timeoutMs
        val buf = ByteArray(512)
        while (true) {
            val i = pending.indexOf(marker)
            if (i >= 0) {
                val before = pending.substring(0, i)
                pending.delete(0, i + marker.length)
                return before
            }
            if (System.currentTimeMillis() > deadline) throw IOException("No reply from the Pico. Is MicroPython installed?")
            val n = conn.bulkTransfer(epIn, buf, buf.size, 200)
            if (n > 0) pending.append(String(buf, 0, n, Charsets.UTF_8))
        }
    }

    private fun exec(code: String): String {
        write(code.toByteArray())
        write(byteArrayOf(4))
        readUntil("OK", 3000)
        readUntil("\u0004", 5000)
        val err = readUntil("\u0004", 3000)
        readUntil(">", 1000)
        return err
    }

    /** Saves [code] to the Pico as main.py and restarts it. [progress] gets 0..1. */
    fun installMain(code: String, progress: (Float) -> Unit) {
        paused = true
        Thread.sleep(250)
        try {
            write("\r\u0003\u0003".toByteArray())
            Thread.sleep(150)
            val junk = ByteArray(512)
            while (conn.bulkTransfer(epIn, junk, junk.size, 100) > 0) Unit
            pending.clear()
            write("\r\u0001".toByteArray())
            readUntil("raw REPL; CTRL-B to exit\r\n>", 3000)
            exec("f=open('main.py','wb')").let { if (it.isNotBlank()) throw IOException(it.trim()) }
            val bytes = code.toByteArray()
            var off = 0
            while (off < bytes.size) {
                val chunk = bytes.copyOfRange(off, minOf(bytes.size, off + 256))
                val lit = chunk.joinToString("") { "\\x%02x".format(it.toInt() and 0xFF) }
                exec("f.write(b'$lit')").let { if (it.isNotBlank()) throw IOException(it.trim()) }
                off += chunk.size
                progress(off.toFloat() / bytes.size)
            }
            exec("f.close()")
            write("\u0002".toByteArray())  // back to the normal REPL
            Thread.sleep(100)
            write("\u0004".toByteArray())  // soft reset: runs the new main.py
        } finally {
            paused = false
        }
    }

    override fun close() {
        running = false
        runCatching { reader.join(500) }
        runCatching { conn.releaseInterface(data) }
        control?.let { runCatching { conn.releaseInterface(it) } }
        conn.close()
    }

    companion object {
        private fun findData(device: UsbDevice): UsbInterface? =
            (0 until device.interfaceCount).map { device.getInterface(it) }
                .firstOrNull { it.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA }

        fun isSerial(device: UsbDevice) = findData(device) != null

        fun open(manager: UsbManager, device: UsbDevice, onText: (String) -> Unit, onLost: () -> Unit): SlotLink {
            val data = findData(device) ?: throw IOException("No USB serial port. Install MicroPython on the Pico first.")
            val control = (0 until device.interfaceCount).map { device.getInterface(it) }
                .firstOrNull { it.interfaceClass == UsbConstants.USB_CLASS_COMM }
            var epIn: UsbEndpoint? = null
            var epOut: UsbEndpoint? = null
            for (i in 0 until data.endpointCount) {
                val ep = data.getEndpoint(i)
                if (ep.type != UsbConstants.USB_ENDPOINT_XFER_BULK) continue
                if (ep.direction == UsbConstants.USB_DIR_IN) epIn = ep else epOut = ep
            }
            val conn = manager.openDevice(device) ?: throw IOException("Could not open the Pico (permission?).")
            if (epIn == null || epOut == null || !conn.claimInterface(data, true)) {
                conn.close()
                throw IOException("Could not open the serial port.")
            }
            control?.let {
                conn.claimInterface(it, true)
                // 115200 8N1 (not 1200, which reboots the Pico into BOOTSEL), then DTR + RTS on.
                val lineCoding = byteArrayOf(0x00, 0xC2.toByte(), 0x01, 0x00, 0, 0, 8)
                conn.controlTransfer(0x21, 0x20, 0, it.id, lineCoding, 7, 1000)
                conn.controlTransfer(0x21, 0x22, 0x03, it.id, null, 0, 1000)
            }
            return SlotLink(conn, control, data, epIn, epOut, onText, onLost)
        }
    }
}
