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
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.HapticFeedbackConstants
import android.view.Gravity
import android.view.View
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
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
    private val ui = Handler(Looper.getMainLooper())

    // What the Pico tells us back. The app only trusts the slot program once it answers "ping".
    private lateinit var controller: TextView
    private val reelState = arrayOfNulls<TextView>(3)
    private lateinit var speedBar: SeekBar
    private lateinit var speedLabel: TextView
    private lateinit var ledCount: EditText
    private var dragging = false
    private var lastSpeedSent = 0L
    private var programVersion = 0          // from "HELLO picoslot <n>", 0 = not heard yet
    private var atPrompt = false            // saw MicroPython's ">>>" prompt: main.py isn't running
    private var oldProgram = false          // saw output from the older slot program
    private var triedRestart = false
    private var checkId = 0
    private val waitingFor = mutableMapOf<String, Long>()   // command -> time sent, until "ok <command>"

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

        controller = findViewById(R.id.controller)
        bind(findViewById(R.id.spinAll), "spin")
        bind(findViewById(R.id.stopAll), "stop")
        bind(findViewById(R.id.payout), "payout")
        buildReels(findViewById(R.id.reels))

        grid(findViewById(R.id.shows), listOf(
            "Rainbow" to "show rainbow", "Marquee" to "show marquee", "Comet" to "show comet",
            "Twinkle" to "show twinkle", "Breathe" to "show breathe", "Cycle all" to "show auto"))
        grid(findViewById(R.id.effects), listOf(
            "Coin" to "coin", "Win" to "win", "Big win" to "bigwin",
            "Jackpot" to "jackpot", "Attract" to "attract", "Lights idle" to "idle"))

        speedLabel = findViewById(R.id.speedLabel)
        speedBar = findViewById(R.id.speed)
        speedSlider()
        val brightLabel = findViewById<TextView>(R.id.brightLabel)
        slider(findViewById(R.id.brightness), 10, { "Brightness · ${it + 5}%" }, brightLabel) {
            "brightness %.2f".format(java.util.Locale.US, (it + 5) / 100f)
        }

        ledCount = findViewById(R.id.ledCount)
        findViewById<Button>(R.id.ledSet).setOnClickListener { setLeds() }
        ledCount.setOnEditorActionListener { _, action, _ -> if (action == EditorInfo.IME_ACTION_DONE) { setLeds(); true } else false }
        controls += ledCount
        controls += findViewById<View>(R.id.ledSet)
        bind(findViewById(R.id.ruler), "ruler")

        findViewById<Button>(R.id.install).setOnClickListener { confirmInstall() }
        controls += findViewById<View>(R.id.install)
        findViewById<Button>(R.id.restart).setOnClickListener { restartProgram() }
        controls += findViewById<View>(R.id.restart)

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

    /** Three columns: REEL n, its live state (from the Pico), START n and STOP n. */
    private fun buildReels(row: LinearLayout) {
        for (i in 0 until 3) {
            val n = i + 1
            val col = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                setBackgroundResource(R.drawable.bg_reel)
                setPadding(dp(8), dp(10), dp(8), dp(8))
            }
            col.addView(TextView(this).apply {
                text = "REEL $n"
                textSize = 11f
                letterSpacing = 0.18f
                setTextColor(getColor(R.color.text_dim))
                typeface = android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL)
            })
            val state = TextView(this).apply {
                textSize = 13f
                setPadding(0, dp(4), 0, dp(8))
            }
            reelState[i] = state
            col.addView(state)
            col.addView(ghost("Start $n", "spin$n"), LinearLayout.LayoutParams(-1, dp(44)))
            col.addView(Button(this).apply {
                text = "Stop $n"
                isAllCaps = false
                textSize = 13f
                setTextColor(getColor(R.color.text))
                setBackgroundResource(R.drawable.bg_button_stop)
                stateListAnimator = null
                minHeight = 0
                minimumHeight = 0
                bind(this, "stop$n")
            }, LinearLayout.LayoutParams(-1, dp(44)).apply { topMargin = dp(6) })
            row.addView(col, LinearLayout.LayoutParams(0, -2, 1f).apply { if (i > 0) marginStart = dp(8) })
        }
        showReels(null)
    }

    /** [spinning] = what the Pico reported, or null when we don't know (not connected / no answer). */
    private fun showReels(spinning: List<Boolean>?) {
        reelState.forEachIndexed { i, v ->
            val on = spinning?.getOrNull(i)
            v?.text = when (on) { true -> "● Spinning"; false -> "● Stopped"; null -> "● —" }
            v?.setTextColor(getColor(when (on) { true -> R.color.ok; false -> R.color.text_dim; null -> R.color.idle }))
        }
    }

    /** Spin speed in percent. Sent while dragging (a few times a second) so the reels change speed live. */
    private fun speedSlider() {
        val prefs = getSharedPreferences("settings", MODE_PRIVATE)
        speedBar.progress = prefs.getInt("speed_pct", 100) - 1
        speedLabel.text = "Spin speed · ${speedBar.progress + 1}%"
        speedBar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(s: SeekBar, p: Int, fromUser: Boolean) {
                speedLabel.text = "Spin speed · ${p + 1}%"
                val now = SystemClock.uptimeMillis()
                if (fromUser && now - lastSpeedSent > 150) { lastSpeedSent = now; send("speed ${p + 1}", quiet = true) }
            }
            override fun onStartTrackingTouch(s: SeekBar) { dragging = true }
            override fun onStopTrackingTouch(s: SeekBar) {
                dragging = false
                prefs.edit().putInt("speed_pct", s.progress + 1).apply()
                send("speed ${s.progress + 1}")
            }
        })
        controls += speedBar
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
        if (!on) { controller.text = ""; showReels(null) }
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
        lines.dropLast(1).filter { it.isNotBlank() && it != ">>> " }.forEach { onLine(it.trim()) }
        // The REPL prompt has no newline after it, so it sits in [partial].
        if (partial.endsWith(">>> ") || partial == ">>>") { atPrompt = true; programVersion = 0 }
    }

    private fun onLine(line: String) {
        when {
            line.startsWith("REELS ") -> {
                // "REELS 1 0 1 SPEED 60": quiet, it drives the reel indicators instead of the console
                val p = line.split(" ")
                showReels(p.drop(1).take(3).map { it == "1" })
                p.indexOf("SPEED").takeIf { it > 0 }?.let { p.getOrNull(it + 1)?.toIntOrNull() }?.let { pct ->
                    if (!dragging) { speedBar.progress = pct - 1; speedLabel.text = "Spin speed · $pct%" }
                }
                return
            }
            line.startsWith("LEDS ") -> {
                line.removePrefix("LEDS ").trim().toIntOrNull()?.let { if (!ledCount.hasFocus()) ledCount.setText(it.toString()) }
                log("LED count set to ${line.removePrefix("LEDS ").trim()}. The Pico will remember it.")
                return
            }
            line.startsWith("HELLO picoslot") -> {
                val first = programVersion == 0
                val words = line.split(" ")
                programVersion = words.getOrNull(2)?.toIntOrNull() ?: 1
                words.getOrNull(4)?.toIntOrNull()?.let { if (!ledCount.hasFocus()) ledCount.setText(it.toString()) }
                atPrompt = false; oldProgram = false
                controller.text = "slot program v$programVersion ✓"
                controller.setTextColor(getColor(R.color.ok))
                if (first && programVersion < BUNDLED_VERSION) {
                    controller.text = "update ready · tap Install"
                    controller.setTextColor(getColor(R.color.warn))
                    log("The Pico has slot program v$programVersion. This app carries v$BUNDLED_VERSION (adds the LED count). " +
                        "Tap \"Install controller on the Pico\" to update.")
                }
                if (first) {
                    log("The slot program is running. Ready to spin.")
                    // Make the Pico match the sliders (it starts at full speed after every power-up).
                    send("speed ${speedBar.progress + 1}", quiet = true)
                    val bright = getSharedPreferences("settings", MODE_PRIVATE).getInt("slider_${R.id.brightness}", 10) + 5
                    send("brightness %.2f".format(java.util.Locale.US, bright / 100f), quiet = true)
                    send("status", quiet = true)
                }
                return
            }
            line.startsWith("ok ") -> { waitingFor.remove(line.removePrefix("ok ").trim()); return }
            line.startsWith("Slot reels ready") || line.startsWith("unknown event:") ||
                line.startsWith("Slot machine ready (") -> oldProgram = true
            line.startsWith(">>>") || line.contains("NameError") -> { atPrompt = true; programVersion = 0 }
        }
        log(line)
    }

    private fun setLeds() {
        val n = ledCount.text.toString().trim().toIntOrNull()
        if (n == null || n < 1 || n > 1000) return log("Type how many LEDs the strip has (1-1000).")
        (getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(ledCount.windowToken, 0)
        ledCount.clearFocus()
        if (programVersion in 1 until 3) log("This needs the newer slot program. Tap \"Install controller on the Pico\" first.")
        send("leds $n")
    }

    // ---- checking that the slot program answers ----

    /** Asks the Pico "ping" and, if nothing sensible comes back, works out why and says so. */
    private fun checkProgram(delayMs: Long = 400) {
        val id = ++checkId
        ui.postDelayed({
            if (id != checkId || link == null || programVersion > 0) return@postDelayed
            controller.text = "checking…"
            controller.setTextColor(getColor(R.color.text_dim))
            send("ping", quiet = true)
            ui.postDelayed({ if (id == checkId && link != null) afterPing() }, 1800)
        }, delayMs)
    }

    private fun afterPing() {
        if (programVersion > 0) return
        when {
            atPrompt && !triedRestart -> {
                triedRestart = true
                log("The Pico is sitting at the MicroPython >>> prompt, so the slot program isn't running. Starting it…")
                softReset()
            }
            oldProgram -> {
                problem("old program · tap Install")
                log("This Pico runs an older slot program that doesn't understand the app's buttons. " +
                    "Tap \"Install controller on the Pico\" below to update it.")
            }
            atPrompt -> {
                problem("program not running")
                log("The slot program still isn't running (no main.py?). Tap \"Install controller on the Pico\".")
            }
            else -> {
                problem("no answer")
                log("No answer from the slot program. Tap \"Restart the program\", or \"Install controller\" if that doesn't help.")
            }
        }
    }

    private fun problem(text: String) {
        controller.text = text
        controller.setTextColor(getColor(R.color.warn))
    }

    /** Ctrl-C stops whatever runs, Ctrl-D soft-resets MicroPython, which starts main.py again. */
    private fun softReset() {
        val l = link ?: return
        programVersion = 0
        worker.execute {
            runCatching { l.sendRaw(3); Thread.sleep(300); l.sendRaw(3); Thread.sleep(200); l.sendRaw(4) }
                .onFailure { runOnUiThread { log("Restart failed: ${it.message}") } }
        }
        checkProgram(2500)
    }

    private fun restartProgram() {
        log("Restarting the program on the Pico…")
        triedRestart = true
        softReset()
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
                    programVersion = 0; atPrompt = false; oldProgram = false; triedRestart = false
                    log("Connected. Checking the slot program…")
                    checkProgram()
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

    private fun send(command: String, quiet: Boolean = false) {
        val l = link ?: return log("Not connected. Tap Connect.")
        if (!quiet) {
            log("> $command")
            // Every command is answered with "ok <command>". Say so if it isn't, instead of failing silently.
            val sentAt = SystemClock.uptimeMillis()
            waitingFor[command] = sentAt
            ui.postDelayed({
                if (waitingFor[command] == sentAt && link != null) {
                    waitingFor.remove(command)
                    log("⚠ The Pico didn't answer \"$command\".")
                    if (programVersion > 0) { programVersion = 0; checkProgram(0) }
                }
            }, 1500)
        }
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
                "Installed. The Pico restarted with the slot program."
            } catch (e: Exception) {
                "Install failed: ${e.message}"
            }
            runOnUiThread {
                log(msg)
                setConnected(link != null, null)
                programVersion = 0; atPrompt = false; oldProgram = false; triedRestart = false
                checkProgram(2000)
            }
        }
    }

    private fun Intent.device(): UsbDevice? =
        if (Build.VERSION.SDK_INT >= 33) getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
        else @Suppress("DEPRECATION") getParcelableExtra(UsbManager.EXTRA_DEVICE)

    companion object {
        private const val ACTION_PERMISSION = "com.picoslot.app.USB_PERMISSION"
        /** VERSION in the combined/main.py this app ships. */
        private const val BUNDLED_VERSION = 3
    }
}
