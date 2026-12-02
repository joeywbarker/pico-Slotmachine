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
 * [installFiles] uses MicroPython's raw REPL to save main.py, sound.py and the sfx/ clips.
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

    /** Raw text with no newline added (Python mode ends its lines with \r like a terminal). */
    fun sendText(text: String) = write(text.toByteArray())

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

    private fun exec(code: String): String = execOut(code).second

    /** Runs [code] in the raw REPL -> (what it printed, its error text). */
    private fun execOut(code: String): Pair<String, String> {
        write(code.toByteArray())
        write(byteArrayOf(4))
        readUntil("OK", 3000)
        val out = readUntil("\u0004", 5000)
        val err = readUntil("\u0004", 3000)
        readUntil(">", 1000)
        return out to err
    }

    private fun check(err: String) { if (err.isNotBlank()) throw IOException(err.trim().lines().last()) }

    /**
     * Saves [files] (path on the Pico -> bytes, folders made as needed) and restarts the program.
     * A file whose size already matches is skipped, so re-installs only send main.py and sound.py.
     * main.py and *.py files are always written ([force] writes every file). Data goes over as base64, 768 bytes per command.
     */
    fun installFiles(files: List<Pair<String, ByteArray>>, force: Boolean = false, progress: (Float) -> Unit) {
        paused = true
        Thread.sleep(250)
        try {
            enterRawRepl()
            check(exec("import os, binascii\nA=binascii.a2b_base64"))
            val dirs = files.map { it.first.substringBeforeLast('/', "") }.filter { it.isNotEmpty() }.distinct()
            dirs.forEach { d -> check(exec("try:\n os.mkdir('$d')\nexcept OSError:\n pass")) }
            val sizes = mutableMapOf<String, Long>()
            dirs.forEach { d ->
                val (out, err) = execOut("for n in os.listdir('$d'):\n print(n, os.stat('$d/'+n)[6])")
                check(err)
                out.lines().forEach { ln -> ln.trim().split(" ").takeIf { it.size == 2 }?.let { sizes["$d/${it[0]}"] = it[1].toLongOrNull() ?: -1 } }
            }
            run {   // top-level files (main.py, slot.mpy, sound.py ...) too, for the free-space check
                val (out, err) = execOut("for n in os.listdir():\n try:\n  print(n, os.stat(n)[6])\n except OSError:\n  pass")
                check(err)
                out.lines().forEach { ln -> ln.trim().split(" ").takeIf { it.size == 2 }?.let { sizes.putIfAbsent(it[0], it[1].toLongOrNull() ?: -1) } }
            }
            val todo = files.filter { (path, bytes) -> force || path.endsWith(".py") || path.endsWith(".mpy") || sizes[path] != bytes.size.toLong() }
            // Refuse before writing anything if the new files can't fit (flash full = half-installed sounds).
            val (freeOut, freeErr) = execOut("s=os.statvfs('/')\nprint(s[0]*s[4])")
            check(freeErr)
            val free = freeOut.trim().toLongOrNull()
            if (free != null) {
                val need = todo.sumOf { (path, bytes) -> bytes.size.toLong() - (sizes[path] ?: 0L).coerceAtLeast(0L) }
                val spare = 16L * 1024   // littlefs needs a few blocks of room to work
                if (need > free - spare)
                    throw IOException("Not enough flash on the Pico: the update needs ${need / 1024} KB more, " +
                        "${free / 1024} KB is free. Delete some of your own sounds (Sounds tab) and try again.")
            }
            val total = todo.sumOf { it.second.size }.coerceAtLeast(1)
            var sent = 0
            for ((path, bytes) in todo) {
                check(exec("f=open('$path','wb')"))
                var off = 0
                while (off < bytes.size) {
                    val n = minOf(768, bytes.size - off)
                    val b64 = android.util.Base64.encodeToString(bytes, off, n, android.util.Base64.NO_WRAP)
                    check(exec("f.write(A('$b64'))"))
                    off += n; sent += n
                    progress(sent.toFloat() / total)
                }
                check(exec("f.close()"))
            }
            write("\u0002".toByteArray())  // back to the normal REPL
            Thread.sleep(100)
            write("\u0004".toByteArray())  // soft reset: runs the new main.py
        } finally {
            paused = false
        }
    }

    private fun enterRawRepl() {
        write("\r\u0003\u0003".toByteArray())
        Thread.sleep(150)
        val junk = ByteArray(512)
        while (conn.bulkTransfer(epIn, junk, junk.size, 100) > 0) Unit
        pending.clear()
        write("\r\u0001".toByteArray())
        readUntil("raw REPL; CTRL-B to exit\r\n>", 3000)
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
