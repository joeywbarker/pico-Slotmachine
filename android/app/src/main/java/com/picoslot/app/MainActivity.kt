package com.picoslot.app

import android.app.Activity
import android.app.AlertDialog
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.drawable.GradientDrawable
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Bundle
import android.view.HapticFeedbackConstants
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import java.util.concurrent.Executors

class MainActivity : Activity() {

    private lateinit var usb: UsbManager
    private lateinit var dot: View
    private lateinit var status: TextView
    private lateinit var console: TextView
    private lateinit var connectButton: Button
    private val controls = mutableListOf<View>()

    private val worker = Executors.newSingleThreadExecutor()
    @Volatile private var link: SlotLink? = null
    private val consoleLines = ArrayDeque<String>()
    private var partial = ""

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                ACTION_PERMISSION -> {
                    val device = intent.device()
                    if (intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false) && device != null) open(device)
                    else log("USB permission denied.")
                }
                UsbManager.ACTION_USB_DEVICE_ATTACHED -> connect()
                UsbManager.ACTION_USB_DEVICE_DETACHED -> disconnect("Pico unplugged.")
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        usb = getSystemService(Context.USB_SERVICE) as UsbManager
        dot = findViewById(R.id.dot)
        status = findViewById(R.id.status)
        console = findViewById(R.id.console)
        connectButton = findViewById(R.id.connect)
        connectButton.setOnClickListener { if (link == null) connect() else disconnect("Disconnected.") }

        bind(findViewById(R.id.spin), "start")
        bind(findViewById(R.id.payout), "payout")

        val stops = findViewById<LinearLayout>(R.id.stops)
        for (i in 1..3) stops.addView(ghost("STOP $i", "stop$i", tall = true), weighted(i > 1))

        grid(findViewById(R.id.shows), listOf(
            "Rainbow" to "show rainbow", "Marquee" to "show marquee", "Comet" to "show comet",
            "Twinkle" to "show twinkle", "Breathe" to "show breathe", "Cycle all" to "show auto"))
        grid(findViewById(R.id.effects), listOf(
            "Coin" to "coin", "Win" to "win", "Big win" to "bigwin",
            "Jackpot" to "jackpot", "Attract" to "attract", "Lights idle" to "idle"))

        val speedLabel = findViewById<TextView>(R.id.speedLabel)
        slider(findViewById(R.id.speed), 250, { "Spin speed · ${it + 200}" }, speedLabel) { "speed ${it + 200}" }
        val brightLabel = findViewById<TextView>(R.id.brightLabel)
        slider(findViewById(R.id.brightness), 10, { "Brightness · ${it + 5}%" }, brightLabel) {
            "brightness %.2f".format(java.util.Locale.US, (it + 5) / 100f)
        }

        findViewById<Button>(R.id.install).setOnClickListener { confirmInstall() }
        controls += findViewById<View>(R.id.install)

        val filter = IntentFilter().apply {
            addAction(ACTION_PERMISSION)
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED)
        else @Suppress("UnspecifiedRegisterReceiverFlag") registerReceiver(receiver, filter)

        setConnected(false)
        log("Plug the slot machine Pico into the phone with a USB-C OTG cable.")
        connect()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == UsbManager.ACTION_USB_DEVICE_ATTACHED && link == null) connect()
    }

    override fun onDestroy() {
        unregisterReceiver(receiver)
        link?.close()
        worker.shutdown()
        super.onDestroy()
    }

    // ---- UI helpers ----

    private fun bind(button: Button, command: String) {
        button.setOnClickListener {
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            send(command)
        }
        controls += button
    }

    private fun ghost(label: String, command: String, tall: Boolean = false) = Button(this).apply {
        text = label
        isAllCaps = false
        textSize = if (tall) 15f else 13f
        setTextColor(getColor(R.color.text))
        setBackgroundResource(R.drawable.bg_button_ghost)
        stateListAnimator = null
        minHeight = 0
        minimumHeight = 0
        bind(this, command)
    }

    private fun weighted(gapStart: Boolean) = LinearLayout.LayoutParams(0, dp(52), 1f).apply {
        if (gapStart) marginStart = dp(8)
    }

    private fun grid(parent: LinearLayout, items: List<Pair<String, String>>) {
        items.chunked(3).forEachIndexed { row, chunk ->
            val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            chunk.forEachIndexed { i, (label, cmd) ->
                line.addView(ghost(label, cmd), LinearLayout.LayoutParams(0, dp(44), 1f).apply { if (i > 0) marginStart = dp(8) })
            }
            parent.addView(line, LinearLayout.LayoutParams(-1, -2).apply { if (row > 0) topMargin = dp(8) })
        }
    }

    private fun slider(bar: SeekBar, start: Int, label: (Int) -> String, labelView: TextView, command: (Int) -> String) {
        val prefs = getSharedPreferences("settings", MODE_PRIVATE)
        val key = "slider_${bar.id}"
        bar.progress = prefs.getInt(key, start)
        labelView.text = label(bar.progress)
        bar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(s: SeekBar, p: Int, fromUser: Boolean) { labelView.text = label(p) }
            override fun onStartTrackingTouch(s: SeekBar) {}
            override fun onStopTrackingTouch(s: SeekBar) {
                prefs.edit().putInt(key, s.progress).apply()
                send(command(s.progress))
            }
        })
        controls += bar
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun setConnected(on: Boolean, name: String? = null) {
        controls.forEach { it.isEnabled = on; it.alpha = if (on) 1f else 0.45f }
        connectButton.text = if (on) "Disconnect" else "Connect"
        status.text = if (on) "Connected${name?.let { " · $it" } ?: ""}" else "Not connected"
        dot.background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(getColor(if (on) R.color.ok else R.color.idle))
        }
    }

    private fun log(text: String) {
        consoleLines.addLast(text)
        while (consoleLines.size > 60) consoleLines.removeFirst()
        console.text = consoleLines.joinToString("\n")
    }

    /** Output from the Pico arrives in pieces; show it line by line. */
    private fun onPicoText(text: String) = runOnUiThread {
        val all = partial + text.replace("\r", "")
        val lines = all.split("\n")
        partial = lines.last()
        lines.dropLast(1).filter { it.isNotBlank() && it != ">>> " }.forEach { log(it) }
    }

    // ---- USB ----

    private fun findPico(): UsbDevice? = usb.deviceList.values.firstOrNull { SlotLink.isSerial(it) }

    private fun connect() {
        if (link != null) return
        val device = findPico() ?: run {
            val boot = usb.deviceList.values.any { it.vendorId == 0x2E8A && it.productId in setOf(0x0003, 0x000F) }
            log(if (boot) "The Pico is in BOOTSEL mode. Install MicroPython with Pico Flasher, then replug."
                else "No Pico found. Check the cable and OTG adapter.")
            return
        }
        if (usb.hasPermission(device)) open(device)
        else {
            val flags = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            usb.requestPermission(device, PendingIntent.getBroadcast(this, 0, Intent(ACTION_PERMISSION).setPackage(packageName), flags))
        }
    }

    private fun open(device: UsbDevice) {
        worker.execute {
            try {
                val l = SlotLink.open(usb, device, ::onPicoText) { runOnUiThread { disconnect("Lost the Pico.") } }
                link = l
                runOnUiThread {
                    setConnected(true, device.productName)
                    log("Connected. Press SPIN!")
                }
            } catch (e: Exception) {
                runOnUiThread { log("Couldn't connect: ${e.message}") }
            }
        }
    }

    private fun disconnect(reason: String) {
        val l = link ?: return
        link = null
        worker.execute { l.close() }
        setConnected(false)
        log(reason)
    }

    private fun send(command: String) {
        val l = link ?: return log("Not connected. Tap Connect.")
        log("> $command")
        worker.execute {
            try { l.send(command) } catch (e: Exception) { runOnUiThread { log("Send failed: ${e.message}") } }
        }
    }

    private fun confirmInstall() {
        AlertDialog.Builder(this)
            .setTitle("Install the slot controller?")
            .setMessage("This replaces main.py on the Pico with the one-Pico slot program (3 reels + light show). " +
                "LED data goes on GP15. Your settings in the old main.py are not kept.")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Install") { _, _ -> install() }
            .show()
    }

    private fun install() {
        val l = link ?: return
        val code = assets.open("main.py").use { String(it.readBytes()) }
        controls.forEach { it.isEnabled = false }
        log("Installing controller (${code.length / 1024} KB)…")
        worker.execute {
            val msg = try {
                var last = -1
                l.installMain(code) { p ->
                    val pct = (p * 100).toInt() / 10 * 10
                    if (pct != last) { last = pct; runOnUiThread { status.text = "Installing… $pct%" } }
                }
                "Installed. The Pico restarted with the slot controller."
            } catch (e: Exception) {
                "Install failed: ${e.message}"
            }
            runOnUiThread {
                log(msg)
                setConnected(link != null, null)
            }
        }
    }

    private fun Intent.device(): UsbDevice? =
        if (Build.VERSION.SDK_INT >= 33) getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
        else @Suppress("DEPRECATION") getParcelableExtra(UsbManager.EXTRA_DEVICE)

    companion object {
        private const val ACTION_PERMISSION = "com.picoslot.app.USB_PERMISSION"
    }
}
