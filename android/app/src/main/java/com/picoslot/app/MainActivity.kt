package com.picoslot.app

import android.app.Activity
import android.app.AlertDialog
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.AdapterView
import android.widget.BaseAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import java.util.concurrent.Executors

/**
 * Pico Slot: service, calibration and diagnostics console for the slot machine Pico.
 * On connect it asks PING and GET:STATE and fills every control from the Pico's answer, so it never
 * overwrites what is saved in the Pico's flash. Changes are live on the Pico; "Save to Pico Flash" keeps them.
 */
class MainActivity : Activity() {

    private lateinit var usb: UsbManager
    private val worker = Executors.newSingleThreadExecutor()
    private val ui = Handler(Looper.getMainLooper())
    @Volatile private var link: SlotLink? = null
    private var partial = ""

    // what the Pico has told us
    private var fw: String? = null                 // from PONG:FW=
    private var legacyVersion = 0                  // from the older "HELLO picoslot <n>"
    private var atPrompt = false                   // MicroPython ">>>" prompt: main.py isn't running
    private var triedRestart = false
    private var replMode = false                   // Python console: slot program stopped, lines go to the >>> REPL
    private var pingId = 0
    private var state: PicoState? = null

    // status bar
    private lateinit var dot: View
    private lateinit var status: TextView
    private lateinit var unsaved: TextView
    private val controls = mutableListOf<View>()

    // tabs
    private lateinit var pages: List<View>
    private val tabButtons = mutableListOf<Button>()

    // Bench & Play
    private val modeButtons = mutableMapOf<String, Button>()
    private val reelState = arrayOfNulls<TextView>(3)
    private lateinit var chipRow: LinearLayout
    private val chips = mutableMapOf<String, Button>()
    private lateinit var briBar: SeekBar
    private lateinit var briLabel: TextView
    private lateinit var speedBar: SeekBar
    private lateinit var speedLabel: TextView
    private lateinit var meter: TextView
    private lateinit var presetBox: LinearLayout
    private lateinit var soundToggle: Button
    private lateinit var attractToggle: Button
    private lateinit var skillStopButton: Button
    private lateinit var autoStopButton: Button
    private lateinit var stopModeNote: TextView
    private lateinit var spinTimeBar: SeekBar
    private lateinit var spinTimeLabel: TextView
    private lateinit var soundBar: SeekBar
    private lateinit var soundLabel: TextView
    private lateinit var soundNote: TextView
    private lateinit var clipPicker: Spinner
    private var presets = mutableListOf<Preset>()
    private val uses = mutableMapOf<String, String>()
    private val dragging = mutableSetOf<SeekBar>()
    private var lastDragSend = 0L

    // Calibration & Pinout
    private val trimBars = Array(3) { arrayOfNulls<SeekBar>(3) }
    private val trimLabels = Array(3) { arrayOfNulls<TextView>(3) }
    private val pinSpinners = mutableMapOf<String, Spinner>()
    private val pinDraft = mutableMapOf<String, Int?>()
    private var pinDraftEdited = false
    private var settingPins = false
    private lateinit var pinWarning: TextView
    private lateinit var ledCount: EditText

    // Diagnostics & Firmware
    private val pills = mutableMapOf<String, TextView>()
    private lateinit var monitorNote: TextView
    private lateinit var fwLabel: TextView
    private lateinit var console: TextView
    private lateinit var consoleBox: LinearLayout
    private lateinit var consoleInput: EditText
    private lateinit var replButton: Button
    private lateinit var replCtrlC: Button
    private val consoleLines = ArrayDeque<String>()

    // Sounds (sound editor)
    private lateinit var lib: SoundLibrary
    private val phone = PhonePlayer()
    private lateinit var soundEvents: LinearLayout
    private lateinit var soundClips: LinearLayout
    private lateinit var soundStatus: TextView
    private var picoClips: Map<String, Int>? = null    // clip -> bytes on the Pico (null = not read yet)
    private var picoFree = 0L
    private val picoMap = mutableMapOf<String, String>()
    private val afterPong = mutableListOf<String>()     // commands to send once the program is back after an upload
    private val forceUpload = mutableSetOf<String>()    // clips changed on the phone that the Pico has an old copy of
    private var uploading = false
    private var syncBlocked = false                     // last automatic upload failed: wait for the next edit

    private val poll = object : Runnable {
        override fun run() {
            if (link == null) return
            if (fw != null) send("GET:STATE", quiet = true)   // also keeps DIAG mode alive on the Pico
            ui.postDelayed(this, POLL_MS)
        }
    }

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
        unsaved = findViewById(R.id.unsaved)
        findViewById<View>(R.id.statusBar).setOnClickListener {
            if (link == null) connect() else confirm("Disconnect from the Pico?", "The cabinet keeps running on its own.", "Disconnect") {
                disconnect("Disconnected.")
            }
        }
        unsaved.setOnClickListener { selectTab(1) }
        pages = listOf(findViewById(R.id.pageBench), findViewById(R.id.pageCal), findViewById(R.id.pageDiag),
            findViewById(R.id.pageSound))
        lib = SoundLibrary(this)
        buildTabs()
        presets = Preset.load(this)
        buildBench(findViewById(R.id.benchBox), findViewById(R.id.benchControls))
        buildCalibration(findViewById(R.id.calBox))
        buildDiagnostics(findViewById(R.id.diagBox))
        buildSounds(findViewById(R.id.soundBox))

        val filter = IntentFilter().apply {
            addAction(ACTION_PERMISSION)
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED)
        else @Suppress("UnspecifiedRegisterReceiverFlag") registerReceiver(receiver, filter)

        selectTab(getSharedPreferences("settings", MODE_PRIVATE).getInt("tab", 0))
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
        ui.removeCallbacksAndMessages(null)
        link?.close()
        worker.shutdown()
        super.onDestroy()
    }

    // ================================================================ tabs

    private fun buildTabs() {
        val row = findViewById<LinearLayout>(R.id.tabs)
        listOf("Bench & Play", "Calibration", "Diagnostics", "Sounds").forEachIndexed { i, label ->
            val b = plainButton(label, 12f) { selectTab(i) }
            tabButtons += b
            row.addView(b, LinearLayout.LayoutParams(0, -1, 1f).apply { if (i > 0) marginStart = dp(6) })
        }
    }

    private fun selectTab(i: Int) {
        pages.forEachIndexed { n, v -> v.visibility = if (n == i) View.VISIBLE else View.GONE }
        tabButtons.forEachIndexed { n, b ->
            b.setBackgroundResource(if (n == i) R.drawable.bg_button_primary else R.drawable.bg_button_ghost)
        }
        getSharedPreferences("settings", MODE_PRIVATE).edit().putInt("tab", i).apply()
    }

    // ================================================================ Bench & Play

    private fun buildBench(box: LinearLayout, bottom: LinearLayout) {
        // Mode toggle
        card(box, "Mode", "Standalone plays the pachislo game on the cabinet buttons. Diagnostic hands the reels to this app " +
            "and shows button presses; the Pico goes back to Standalone 8 s after the app stops talking.").also { c ->
            val line = LinearLayout(this)
            listOf("STANDALONE" to "Standalone Mode", "DIAG" to "Diagnostic Mode").forEachIndexed { i, (m, label) ->
                val b = plainButton(label) { send("MODE:$m") }
                modeButtons[m] = b
                controls += b
                line.addView(b, LinearLayout.LayoutParams(0, dp(46), 1f).apply { if (i > 0) marginStart = dp(8) })
            }
            c.addView(line, lp(top = 12))
        }

        // Light presets and brightness
        card(box, "Lights", null).also { c ->
            chipRow = LinearLayout(this)
            c.addView(HorizontalScrollView(this).apply {
                isHorizontalScrollBarEnabled = false
                addView(chipRow)
            }, lp(top = 10))
            buildChips()
            briLabel = label("Master brightness")
            c.addView(briLabel, lp(top = 14))
            briBar = SeekBar(this).apply { max = 255 }
            c.addView(briBar, lp(top = 4))
            seek(briBar, { "Master brightness · $it / 255 (${it * 100 / 255}%)" }, briLabel) { v, final ->
                if (final) send("LED:BRI:$v") else send("LED:BRI:$v", quiet = true)
            }
        }

        // Spin speed (live, not saved on the Pico)
        card(box, "Spin speed", null).also { c ->
            speedLabel = label("")
            c.addView(speedLabel, lp(top = 6))
            speedBar = SeekBar(this).apply { max = 99; progress = getSharedPreferences("settings", MODE_PRIVATE).getInt("speed_pct", 100) - 1 }
            c.addView(speedBar, lp(top = 4))
            seek(speedBar, { "Spin speed · ${it + 1}%" }, speedLabel) { v, final ->
                if (final) getSharedPreferences("settings", MODE_PRIVATE).edit().putInt("speed_pct", v + 1).apply()
                send("speed ${v + 1}", quiet = !final)
            }
        }

        // Cabinet sound: everything here plays out of the cabinet's speaker, never the phone.
        card(box, "Cabinet sound", "Sound effects play from the cabinet speaker (the Pico's sound pin into the amp). " +
            "The phone stays silent.").also { c ->
            soundNote = label("").apply { setTextColor(getColor(R.color.warn)) }
            c.addView(soundNote, lp(top = 4))
            soundToggle = plainButton("Sound: —") {
                val on = state?.soundOn ?: return@plainButton toast("This Pico's program has no sound yet. Install controller first.")
                send(if (on) "SND:OFF" else "SND:ON")
                ui.postDelayed(refresh, 300)
            }.also { controls += it }
            c.addView(soundToggle, LinearLayout.LayoutParams(-1, dp(46)).apply { topMargin = dp(10) })
            attractToggle = plainButton("Attract jingle: —") {
                val on = state?.attractSound ?: return@plainButton toast("Tap Install controller first: this Pico's program can't switch the jingle off.")
                send(if (on) "SND:ATTRACT:OFF" else "SND:ATTRACT:ON")
                ui.postDelayed(refresh, 300)
            }.also { controls += it }
            c.addView(attractToggle, LinearLayout.LayoutParams(-1, dp(46)).apply { topMargin = dp(8) })
            soundLabel = label("")
            c.addView(soundLabel, lp(top = 12))
            soundBar = SeekBar(this).apply { max = 10; progress = 2 }
            c.addView(soundBar, lp(top = 4))
            seek(soundBar, { "Volume · $it / 10" }, soundLabel) { v, final ->
                if (final) { send("SND:VOL:$v"); ui.postDelayed(refresh, 300) }
            }
            val line = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
            clipPicker = Spinner(this).apply {
                adapter = object : android.widget.ArrayAdapter<String>(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, SOUND_CLIPS) {
                    override fun getView(pos: Int, convert: View?, parent: ViewGroup) =
                        (super.getView(pos, convert, parent) as TextView).apply { setTextColor(getColor(R.color.text)); textSize = 13f }
                }
                setBackgroundResource(R.drawable.bg_field)
            }
            controls += clipPicker
            line.addView(clipPicker, LinearLayout.LayoutParams(0, dp(44), 1f))
            line.addView(plainButton("▶ Play", 13f) { send("SND:TEST:${clipPicker.selectedItem}") }.also { controls += it },
                LinearLayout.LayoutParams(dp(84), dp(44)).apply { marginStart = dp(8) })
            line.addView(plainButton("■", 13f) { send("SND:STOP") }.also { controls += it },
                LinearLayout.LayoutParams(dp(52), dp(44)).apply { marginStart = dp(8) })
            c.addView(line, lp(top = 10))
            c.addView(label("Carrier (pick the one that whistles least on your amp; Save to Pico Flash keeps it)"), lp(top = 12))
            grid(c, listOf("122 kHz (clearest)" to "SND:PWM:10", "244 kHz" to "SND:PWM:9", "488 kHz" to "SND:PWM:8"), cols = 3)
        }

        // Pachislo game (STANDALONE)
        card(box, "Pachislo game", "Works in Standalone Mode. Credits are pretend play tokens.").also { c ->
            meter = TextView(this).apply {
                textSize = 15f; typeface = Typeface.MONOSPACE; setTextColor(getColor(R.color.warn)); text = "CREDIT --   BET -   GAMES --"
            }
            c.addView(meter, lp(top = 10))
            grid(c, listOf("BET +1" to "bet", "MAX BET" to "maxbet", "CASH OUT" to "cashout", "Payout show" to "payout"), cols = 4)
        }

        // How the reels stop in the game: STOP buttons (skill stop) or by themselves like a regular slot machine.
        card(box, "How the reels stop", null).also { c ->
            stopModeNote = label("")
            c.addView(stopModeNote, lp(top = 4))
            val line = LinearLayout(this)
            fun pick(mode: String) {
                if (state?.stopMode == null) return toast("Tap Install controller first: this Pico's program only has STOP buttons.")
                send("CFG:STOPMODE:$mode")
                ui.postDelayed(refresh, 300)
            }
            skillStopButton = plainButton("STOP buttons", 13f) { pick("SKILL") }.also { controls += it }
            autoStopButton = plainButton("Auto stop", 13f) { pick("AUTO") }.also { controls += it }
            line.addView(skillStopButton, LinearLayout.LayoutParams(0, dp(44), 1f))
            line.addView(autoStopButton, LinearLayout.LayoutParams(0, dp(44), 1f).apply { marginStart = dp(6) })
            c.addView(line, lp(top = 10))
            spinTimeLabel = label("")
            c.addView(spinTimeLabel, lp(top = 12))
            spinTimeBar = SeekBar(this).apply { max = 18; progress = 4 }      // 1.0 to 10.0 s in 0.5 s steps
            c.addView(spinTimeBar, lp(top = 4))
            seek(spinTimeBar, { "Auto stop spin time · about ${spinSecs(it)} s (varies every spin)" }, spinTimeLabel) { v, final ->
                if (final) { send("CFG:SPINTIME:${1000 + v * 500}"); ui.postDelayed(refresh, 300) }
            }
        }

        // Custom patterns (pattern editor)
        card(box, "Custom light patterns", null).also { c ->
            presetBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            c.addView(presetBox, lp(top = 10))
            c.addView(plainButton("+ New light pattern") { editPattern(null) }, LinearLayout.LayoutParams(-1, dp(44)).apply { topMargin = dp(10) })
            showPresets()
        }

        // Bottom panel: reel state, SPIN ALL / STOP ALL, STOP 1-3
        val states = LinearLayout(this)
        for (i in 0 until 3) {
            val v = TextView(this).apply { gravity = Gravity.CENTER; textSize = 12f }
            reelState[i] = v
            states.addView(v, LinearLayout.LayoutParams(0, -2, 1f))
        }
        bottom.addView(states)
        val big = LinearLayout(this)
        big.addView(styledButton("SPIN ALL", R.drawable.bg_button_gold, 17f) { send("SPIN:ALL") }.also { controls += it },
            LinearLayout.LayoutParams(0, dp(58), 1f))
        big.addView(styledButton("STOP ALL", R.drawable.bg_button_stop, 17f) { send("STOP:ALL") }.also { controls += it },
            LinearLayout.LayoutParams(0, dp(58), 1f).apply { marginStart = dp(8) })
        bottom.addView(big, lp(top = 8))
        val stops = LinearLayout(this)
        for (i in 1..3) {
            stops.addView(styledButton("STOP $i", R.drawable.bg_button_stop, 15f) { send("STOP:$i") }.also { controls += it },
                LinearLayout.LayoutParams(0, dp(52), 1f).apply { if (i > 1) marginStart = dp(8) })
        }
        bottom.addView(stops, lp(top = 8))
        showReels(null)
    }

    private val builtInShows = listOf(
        "auto" to "Cycle all", "attract" to "Pachi attract", "chase" to "Spin chase", "strobe" to "Win strobe",
        "jackpot" to "Bonus jackpot", "bonus" to "Bonus games", "reels" to "Reel stripes", "rainbow" to "Rainbow",
        "marquee" to "Marquee", "comet" to "Comet", "twinkle" to "Twinkle", "breathe" to "Breathe")

    private fun buildChips() {
        chipRow.removeAllViews()
        chips.clear()
        (builtInShows + presets.map { it.name to "★ ${it.name}" }).forEachIndexed { i, (id, label) ->
            val b = plainButton(label, 13f) { send("LED:PRESET:$id") }
            b.setPadding(dp(14), 0, dp(14), 0)
            chips[id] = b
            controls += b
            b.isEnabled = link != null; b.alpha = if (link != null) 1f else 0.45f
            chipRow.addView(b, LinearLayout.LayoutParams(-2, dp(40)).apply { if (i > 0) marginStart = dp(6) })
        }
        markChip(state?.preset)
    }

    private fun markChip(id: String?) {
        chips.forEach { (k, b) -> b.setBackgroundResource(if (k == id) R.drawable.bg_button_primary else R.drawable.bg_button_ghost) }
    }

    /** [spinning] = what the Pico reported, or null when we don't know. */
    private fun showReels(spinning: List<Boolean>?) {
        reelState.forEachIndexed { i, v ->
            val on = spinning?.getOrNull(i)
            v?.text = "REEL ${i + 1} " + when (on) { true -> "● spinning"; false -> "● stopped"; null -> "● —" }
            v?.setTextColor(getColor(when (on) { true -> R.color.ok; false -> R.color.text_dim; null -> R.color.idle }))
        }
    }

    // ================================================================ Calibration & Pinout

    private fun buildCalibration(box: LinearLayout) {
        for (r in 0 until 3) {
            card(box, "Reel ${r + 1} servo trim", if (r == 0) "360° servos: Stop = standing still, Max = full speed. " +
                "If a stopped reel creeps, JOG its stop pulse until it holds still. 180° servos: Min/Max = 0°/180°." else null).also { c ->
                listOf("Min", "Max", "Stop").forEachIndexed { k, name ->
                    val l = label("$name · — µs")
                    trimLabels[r][k] = l
                    c.addView(l, lp(top = if (k == 0) 10 else 8))
                    val bar = SeekBar(this).apply { max = TRIM_MAX - TRIM_MIN }
                    trimBars[r][k] = bar
                    c.addView(bar, lp(top = 2))
                    seek(bar, { "$name · ${it + TRIM_MIN} µs" }, l) { _, final -> if (final) sendTrim(r, k) }
                }
                val jog = LinearLayout(this)
                listOf(-10, -1, 1, 10).forEachIndexed { i, d ->
                    val b = plainButton(if (d > 0) "+$d µs" else "$d µs", 13f) { send("JOG:${r + 1}:$d") }
                    controls += b
                    jog.addView(b, LinearLayout.LayoutParams(0, dp(42), 1f).apply { if (i > 0) marginStart = dp(6) })
                }
                c.addView(label("JOG stop pulse (reel must be stopped)"), lp(top = 12))
                c.addView(jog, lp(top = 6))
            }
        }

        card(box, "Pinout", "Already-used GPIOs are greyed out and GP23-GP25 can't be picked. " +
            "Servos on one PWM slice (GP0+GP1, GP2+GP3...) get a warning; the Pico refuses them.").also { c ->
            pinWarning = TextView(this).apply { textSize = 13f; setTextColor(getColor(R.color.warn)); visibility = View.GONE }
            c.addView(pinWarning, lp(top = 8))
            Pins.ROLES.forEach { role ->
                val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
                row.addView(TextView(this).apply {
                    text = "${role.label}  (${role.key})"; textSize = 14f; setTextColor(getColor(R.color.text))
                }, LinearLayout.LayoutParams(0, -2, 1f))
                val sp = Spinner(this, Spinner.MODE_DROPDOWN).apply { setBackgroundResource(R.drawable.bg_field) }
                sp.adapter = PinAdapter(role)
                sp.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                    override fun onItemSelected(p: AdapterView<*>?, v: View?, pos: Int, id: Long) {
                        if (settingPins) return
                        val gp = (sp.adapter as PinAdapter).gpAt(pos)
                        if (pinDraft[role.key] == gp) return
                        pinDraft[role.key] = gp
                        pinDraftEdited = true
                        refreshPins()
                    }
                    override fun onNothingSelected(p: AdapterView<*>?) {}
                }
                pinSpinners[role.key] = sp
                controls += sp
                row.addView(sp, LinearLayout.LayoutParams(dp(120), dp(42)))
                c.addView(row, lp(top = 8))
            }
            val line = LinearLayout(this)
            line.addView(plainButton("Undo pin edits") { pinDraftEdited = false; state?.let { loadPins(it.pins) } },
                LinearLayout.LayoutParams(0, dp(44), 1f))
            line.addView(styledButton("Apply pins", R.drawable.bg_button_primary, 14f) {
                send(Pins.command(pinDraft, state?.audio != null)); pinDraftEdited = false
            }.also { controls += it }, LinearLayout.LayoutParams(0, dp(44), 1f).apply { marginStart = dp(8) })
            c.addView(line, lp(top = 12))
        }

        card(box, "LED strip", "How many LEDs the strip has (1-300). The ruler lights every 10th LED red, 50th blue, 100th green.").also { c ->
            val line = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
            ledCount = EditText(this).apply {
                hint = "200"; isSingleLine = true; inputType = android.text.InputType.TYPE_CLASS_NUMBER
                imeOptions = EditorInfo.IME_ACTION_DONE; gravity = Gravity.CENTER
                setTextColor(getColor(R.color.text)); setHintTextColor(getColor(R.color.text_dim)); setBackgroundResource(R.drawable.bg_field)
                setOnEditorActionListener { _, a, _ -> if (a == EditorInfo.IME_ACTION_DONE) { setLeds(); true } else false }
            }
            controls += ledCount
            line.addView(ledCount, LinearLayout.LayoutParams(dp(90), dp(44)))
            line.addView(plainButton("Set") { setLeds() }.also { controls += it }, LinearLayout.LayoutParams(0, dp(44), 1f).apply { marginStart = dp(8) })
            line.addView(plainButton("Show ruler") { send("ruler") }.also { controls += it }, LinearLayout.LayoutParams(0, dp(44), 1f).apply { marginStart = dp(8) })
            c.addView(line, lp(top = 10))
        }

        card(box, "Save", "Everything above is live on the Pico straight away. Save it to the Pico's flash so it survives power-off.").also { c ->
            c.addView(styledButton("Save to Pico Flash", R.drawable.bg_button_primary, 16f) { send("CFG:SAVE") }.also { controls += it },
                LinearLayout.LayoutParams(-1, dp(52)).apply { topMargin = dp(12) })
            c.addView(plainButton("Reset Defaults") {
                confirm("Reset the Pico to factory defaults?",
                    "LED count 200, brightness 100, default pins (servos GP0/GP2/GP4) and trims, saved to flash straight away.", "Reset") {
                    send("CFG:RESET")
                }
            }.also { controls += it }, LinearLayout.LayoutParams(-1, dp(44)).apply { topMargin = dp(8) })
        }

        card(box, "Profiles on this phone", "Keep named setups like \"Main Cabinet 200-LED\" or \"Bench Test\". " +
            "Loading one sends it to the Pico live; then Save to Pico Flash.").also { c ->
            val line = LinearLayout(this)
            line.addView(plainButton("Save profile…") { saveProfile() }.also { controls += it }, LinearLayout.LayoutParams(0, dp(44), 1f))
            line.addView(plainButton("Load profile…") { loadProfile() }.also { controls += it },
                LinearLayout.LayoutParams(0, dp(44), 1f).apply { marginStart = dp(8) })
            c.addView(line, lp(top = 10))
        }
    }

    /** Pin dropdown for one role: "Not used" (optional pins), then GP0-GP29 without GP23-25; GPIOs other pins use are disabled. */
    private inner class PinAdapter(val role: PinRole) : BaseAdapter() {
        private val items: List<Int?> = (if (role.required) emptyList() else listOf<Int?>(null)) + Pins.USABLE
        fun gpAt(pos: Int) = items[pos]
        fun positionOf(gp: Int?) = items.indexOf(gp).coerceAtLeast(0)
        private fun taken(gp: Int?) = gp != null && pinDraft.any { (k, v) -> k != role.key && v == gp }
        override fun getCount() = items.size
        override fun getItem(pos: Int) = items[pos]
        override fun getItemId(pos: Int) = pos.toLong()
        override fun areAllItemsEnabled() = false
        override fun isEnabled(pos: Int) = !taken(items[pos])
        private fun labelFor(pos: Int) = items[pos]?.let { "GP$it" } ?: "Not used"
        override fun getView(pos: Int, convert: View?, parent: ViewGroup?) = (convert as? TextView ?: TextView(this@MainActivity)).apply {
            text = labelFor(pos); textSize = 14f; gravity = Gravity.CENTER; setTextColor(getColor(R.color.text))
        }
        override fun getDropDownView(pos: Int, convert: View?, parent: ViewGroup?) = (convert as? TextView ?: TextView(this@MainActivity)).apply {
            val used = taken(items[pos])
            text = labelFor(pos) + if (used) "  (in use)" else ""
            textSize = 15f; setPadding(dp(16), dp(12), dp(16), dp(12))
            setBackgroundColor(getColor(R.color.card))
            setTextColor(getColor(if (used) R.color.idle else R.color.text))
        }
    }

    private fun loadPins(pins: Map<String, Int?>) {
        pinDraft.clear()
        pinDraft.putAll(pins)
        settingPins = true
        Pins.ROLES.forEach { r -> pinSpinners[r.key]?.let { sp -> sp.setSelection((sp.adapter as PinAdapter).positionOf(pins[r.key])) } }
        settingPins = false
        refreshPins()
    }

    private fun refreshPins() {
        pinSpinners.values.forEach { (it.adapter as BaseAdapter).notifyDataSetChanged() }
        val warn = Pins.sliceWarnings(pinDraft)
        pinWarning.text = warn.joinToString("\n") { "⚠ $it" } + if (pinDraftEdited) "\nPin edits not sent yet: tap Apply pins." else ""
        pinWarning.visibility = if (warn.isNotEmpty() || pinDraftEdited) View.VISIBLE else View.GONE
    }

    /** Sends one reel's trim, keeping Min ≤ Stop ≤ Max around the slider that moved ([moved] 0 min, 1 max, 2 stop). */
    private fun sendTrim(r: Int, moved: Int) {
        val v = IntArray(3) { (trimBars[r][it]?.progress ?: 0) + TRIM_MIN }
        when (moved) {
            0 -> { if (v[0] >= v[1]) v[0] = v[1] - 1; if (v[2] < v[0]) v[2] = v[0] }
            1 -> { if (v[1] <= v[0]) v[1] = v[0] + 1; if (v[2] > v[1]) v[2] = v[1] }
            else -> v[2] = v[2].coerceIn(v[0], v[1])
        }
        showTrim(r, v)
        send("CFG:TRIM:${r + 1}:${v[0]},${v[1]},${v[2]}")
    }

    private fun showTrim(r: Int, v: IntArray) {
        listOf("Min", "Max", "Stop").forEachIndexed { k, name ->
            val bar = trimBars[r][k] ?: return@forEachIndexed
            if (bar in dragging) return@forEachIndexed
            bar.progress = v[k] - TRIM_MIN
            trimLabels[r][k]?.text = "$name · ${v[k]} µs"
        }
    }

    private fun setLeds() {
        val n = ledCount.text.toString().trim().toIntOrNull()
        if (n == null || n !in 1..300) return toast("Type how many LEDs the strip has (1-300).")
        (getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(ledCount.windowToken, 0)
        ledCount.clearFocus()
        send("CFG:LEDS:$n")
    }

    private fun saveProfile() {
        val s = state ?: return toast("Connect to the Pico first, so the profile has its settings.")
        val name = EditText(this).apply {
            hint = "Main Cabinet 200-LED"; isSingleLine = true
            setTextColor(getColor(R.color.text)); setHintTextColor(getColor(R.color.text_dim))
        }
        AlertDialog.Builder(this).setTitle("Save the Pico's settings as")
            .setView(LinearLayout(this).apply { setPadding(dp(20), dp(8), dp(20), 0); addView(name, LinearLayout.LayoutParams(-1, -2)) })
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Save") { _, _ ->
                val n = name.text.toString().trim().ifEmpty { "Profile ${Profile.load(this).size + 1}" }
                Profile.save(this, Profile.load(this).filter { it.name != n } + Profile.from(n, s))
                toast("Saved profile \"$n\" on this phone.")
            }.show()
    }

    private fun loadProfile() {
        val list = Profile.load(this)
        if (list.isEmpty()) return toast("No profiles yet. Save one first.")
        AlertDialog.Builder(this).setTitle("Load profile")
            .setItems(list.map { "${it.name} · ${it.leds} LEDs" }.toTypedArray()) { _, i ->
                list[i].commands(state?.audio != null).forEach { send(it) }
                toast("Sent \"${list[i].name}\" to the Pico. Tap Save to Pico Flash to keep it.")
            }
            .setNeutralButton("Delete…") { _, _ ->
                AlertDialog.Builder(this).setTitle("Delete which profile?")
                    .setItems(list.map { it.name }.toTypedArray()) { _, i -> Profile.save(this, list.filterIndexed { n, _ -> n != i }) }
                    .setNegativeButton("Cancel", null).show()
            }
            .setNegativeButton("Cancel", null).show()
    }

    // ================================================================ Diagnostics & Firmware

    private fun buildDiagnostics(box: LinearLayout) {
        card(box, "Live input monitor", null).also { c ->
            monitorNote = TextView(this).apply { textSize = 13f; setTextColor(getColor(R.color.text_dim)) }
            c.addView(monitorNote, lp(top = 4))
            listOf(listOf("B1" to "STOP 1", "B2" to "STOP 2", "B3" to "STOP 3", "BS" to "Spin"),
                listOf("BET" to "BET", "MAXBET" to "MAX BET", "CASH" to "CASH OUT", "RST" to "RESET")).forEach { group ->
                val line = LinearLayout(this)
                group.forEachIndexed { i, (id, name) ->
                    val p = TextView(this).apply { text = name; gravity = Gravity.CENTER; textSize = 13f }
                    pills[id] = p
                    line.addView(p, LinearLayout.LayoutParams(0, dp(40), 1f).apply { if (i > 0) marginStart = dp(6) })
                }
                c.addView(line, lp(top = 10))
            }
            pills.keys.forEach { setPill(it, false) }
        }

        card(box, "LED strip test", "Runs 60 s at the brightness cap. Pick a light preset (or Resume show) to end it.").also { c ->
            grid(c, listOf("Red" to "LED:TEST:RED", "Green" to "LED:TEST:GREEN", "Blue" to "LED:TEST:BLUE",
                "Walking pixel" to "LED:TEST:WALK", "Blackout" to "LED:TEST:OFF"), cols = 3)
            c.addView(plainButton("Resume show") { send("LED:PRESET:${state?.preset ?: "auto"}") }.also { controls += it },
                LinearLayout.LayoutParams(-1, dp(44)).apply { topMargin = dp(8) })
        }

        card(box, "Firmware", null).also { c ->
            fwLabel = TextView(this).apply { textSize = 14f; setTextColor(getColor(R.color.text)) }
            c.addView(fwLabel, lp(top = 4))
            c.addView(styledButton("Reboot to BOOTSEL & Open Pico Flasher", R.drawable.bg_button_primary, 14f) { rebootToFlasher() },
                LinearLayout.LayoutParams(-1, dp(52)).apply { topMargin = dp(12) })
            c.addView(plainButton("Install controller on the Pico") { confirmInstall() }.also { controls += it },
                LinearLayout.LayoutParams(-1, dp(44)).apply { topMargin = dp(8) })
            c.addView(plainButton("Restart the program") { restartProgram() }.also { controls += it },
                LinearLayout.LayoutParams(-1, dp(44)).apply { topMargin = dp(8) })
        }

        card(box, null, null).also { c ->
            val head = plainButton("▸ Serial console (TX / RX)", 13f) {}
            head.gravity = Gravity.CENTER_VERTICAL or Gravity.START
            head.setPadding(dp(14), 0, dp(14), 0)
            c.addView(head, LinearLayout.LayoutParams(-1, dp(44)))
            consoleBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; visibility = View.GONE }
            console = TextView(this).apply {
                textSize = 11f; typeface = Typeface.MONOSPACE; setTextColor(getColor(R.color.text_dim)); setTextIsSelectable(true)
            }
            consoleBox.addView(console, lp(top = 8))
            val line = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
            val input = EditText(this).apply {
                hint = "GET:STATE"; isSingleLine = true; textSize = 13f; typeface = Typeface.MONOSPACE
                setTextColor(getColor(R.color.text)); setHintTextColor(getColor(R.color.text_dim)); setBackgroundResource(R.drawable.bg_field)
                setPadding(dp(10), 0, dp(10), 0)
                imeOptions = EditorInfo.IME_ACTION_SEND
                inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            }
            consoleInput = input
            val sendLine = {
                val t = input.text.toString()
                if (replMode) { sendRepl(t); input.setText("") }        // blank lines matter in Python (end a block)
                else t.trim().takeIf { it.isNotEmpty() }?.let { send(it); input.setText("") }
            }
            input.setOnEditorActionListener { _, _, _ -> sendLine(); true }
            line.addView(input, LinearLayout.LayoutParams(0, dp(42), 1f))
            line.addView(plainButton("Send", 13f) { sendLine() }, LinearLayout.LayoutParams(dp(76), dp(42)).apply { marginStart = dp(8) })
            consoleBox.addView(line, lp(top = 8))
            val replRow = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
            replButton = plainButton("🐍 Python mode (>>> prompt)", 13f) { if (replMode) exitRepl() else enterRepl() }
            replRow.addView(replButton, LinearLayout.LayoutParams(0, dp(42), 1f))
            replCtrlC = plainButton("Ctrl-C", 13f) { link?.let { l -> worker.execute { runCatching { l.sendRaw(3) } } } }
            replCtrlC.visibility = View.GONE
            replRow.addView(replCtrlC, LinearLayout.LayoutParams(dp(84), dp(42)).apply { marginStart = dp(8) })
            consoleBox.addView(replRow, lp(top = 8))
            consoleBox.addView(label("Python mode stops the slot program and talks to MicroPython directly, e.g. " +
                "import os; os.listdir() or print(open('config.json').read()). Tap Back to slot program when done.").apply { textSize = 11f },
                lp(top = 4))
            c.addView(consoleBox)
            head.setOnClickListener {
                val open = consoleBox.visibility != View.VISIBLE
                consoleBox.visibility = if (open) View.VISIBLE else View.GONE
                head.text = (if (open) "▾" else "▸") + " Serial console (TX / RX)"
            }
        }
        showFirmware()
    }

    private fun setPill(id: String, down: Boolean) {
        pills[id]?.apply {
            background = GradientDrawable().apply {
                cornerRadius = dp(20).toFloat()
                setColor(getColor(if (down) R.color.ok else R.color.card))
                setStroke(dp(1), getColor(if (down) R.color.ok else R.color.card_stroke))
            }
            setTextColor(getColor(if (down) R.color.bg else R.color.text_dim))
        }
    }

    /** FW_VERSION read from the main.py this APK ships, so the label can't go stale. */
    private val BUNDLED_FW: String by lazy {
        runCatching {
            assets.open("main.py").bufferedReader().useLines { lines ->
                lines.firstNotNullOfOrNull { Regex("^FW_VERSION = \"([^\"]+)\"").find(it)?.groupValues?.get(1) }
            }
        }.getOrNull() ?: "?"
    }

    private val appVersion: String by lazy {
        runCatching { packageManager.getPackageInfo(packageName, 0).versionName }.getOrNull() ?: "?"
    }

    private fun showFirmware() {
        fwLabel.text = when {
            fw != null && fw == BUNDLED_FW -> "Slot firmware v$fw ✓ (app v$appVersion carries v$BUNDLED_FW)"
            fw != null -> "Slot firmware v$fw. App v$appVersion carries v$BUNDLED_FW: tap Install controller to update."
            legacyVersion > 0 -> "Older slot program v$legacyVersion. Tap Install controller to update to v$BUNDLED_FW."
            link == null -> "Not connected"
            else -> "Checking…"
        }
        fwLabel.setTextColor(getColor(if ((fw == null && legacyVersion > 0) || (fw != null && fw != BUNDLED_FW)) R.color.warn else R.color.text))
    }

    /** SYS:BOOTSEL, wait 500 ms, then hand over to Pico Flasher. */
    private fun rebootToFlasher() {
        if (link != null) {
            if (fw == null) return toast("The Pico needs slot firmware 2.x for this. Tap Install controller first.")
            send("SYS:BOOTSEL")
            ui.postDelayed({ openFlasher() }, 500)
        } else openFlasher()
    }

    private fun openFlasher() {
        val handoff = Intent(FLASHER_ACTION).setPackage(FLASHER_PACKAGE).putExtra("source", packageName)
        val intent = if (handoff.resolveActivity(packageManager) != null) handoff else packageManager.getLaunchIntentForPackage(FLASHER_PACKAGE)
        if (intent == null) {
            toast("Pico Flasher isn't installed. Get it from github.com/joeywbarker/picoflasher/releases", long = true)
            return
        }
        runCatching { startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
            .onFailure { toast("Couldn't open Pico Flasher: ${it.message}") }
    }

    // ================================================================ custom light patterns

    private fun editPattern(start: Preset?) {
        PatternEditor(this, start,
            onTry = { send("preset try ${it.args()}") },
            onSave = { pr ->
                presets.removeAll { it.name == pr.name }
                presets.add(pr)
                Preset.save(this, presets)
                showPresets()
                send("preset save ${pr.name} ${pr.args()}")
            }).show()
    }

    private fun showPresets() {
        presetBox.removeAllViews()
        buildChips()
        if (presets.isEmpty()) {
            presetBox.addView(TextView(this).apply {
                text = "No custom patterns yet. Make one, try it on the strip, then pick when the game uses it."
                textSize = 13f; setTextColor(getColor(R.color.text_dim))
            })
            return
        }
        presets.forEachIndexed { n, pr ->
            val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
            row.addView(PatternPreview(this).apply { preset = pr }, LinearLayout.LayoutParams(dp(70), -2))
            val usedFor = uses.filterValues { it == pr.name }.keys.joinToString(", ")
            row.addView(TextView(this).apply {
                text = pr.name + if (usedFor.isNotEmpty()) "\n$usedFor" else ""
                textSize = 13f; setTextColor(getColor(R.color.text)); setPadding(dp(10), 0, dp(6), 0)
                setOnClickListener { editPattern(pr) }
            }, LinearLayout.LayoutParams(0, -2, 1f))
            row.addView(plainButton("Use for…", 12f) { useFor(pr) }.apply { setOnLongClickListener { deletePattern(pr); true } },
                LinearLayout.LayoutParams(dp(84), dp(38)))
            presetBox.addView(row, LinearLayout.LayoutParams(-1, -2).apply { if (n > 0) topMargin = dp(8) })
        }
        presetBox.addView(TextView(this).apply {
            text = "Tap a name to edit it, the ★ chip above to play it. Long-press \"Use for…\" to delete."
            textSize = 11f; setTextColor(getColor(R.color.text_dim)); setPadding(0, dp(6), 0, 0)
        })
    }

    private fun useFor(pr: Preset) {
        val slots = Preset.SLOTS
        val checked = BooleanArray(slots.size) { uses[slots[it].first] == pr.name }
        AlertDialog.Builder(this)
            .setTitle("Use \"${pr.name}\" for")
            .setMultiChoiceItems(slots.map { it.second }.toTypedArray(), checked) { _, i, on -> checked[i] = on }
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Send") { _, _ ->
                send("preset save ${pr.name} ${pr.args()}", quiet = true)
                slots.forEachIndexed { i, (slot, _) ->
                    val was = uses[slot] == pr.name
                    if (checked[i] && !was) send("preset use $slot ${pr.name}")
                    if (!checked[i] && was) send("preset use $slot none")
                }
                ui.postDelayed({ send("preset list", quiet = true) }, 600)
            }.show()
    }

    private fun deletePattern(pr: Preset) {
        confirm("Delete ${pr.name}?", "Removes it from the phone and the Pico. The game goes back to its built-in show for those moments.", "Delete") {
            presets.removeAll { it.name == pr.name }
            Preset.save(this, presets)
            uses.values.removeAll { it == pr.name }
            showPresets()
            send("preset del ${pr.name}")
        }
    }

    // ================================================================ what the Pico says

    private fun onPicoText(text: String) = runOnUiThread {
        if (replMode) {                                   // Python mode: show everything as it comes
            val all = partial + text.replace("\r", "")
            val lines = all.split("\n")
            partial = lines.last()
            lines.dropLast(1).forEach { log(it) }
            if (partial.endsWith(">>> ") || partial.endsWith("... ")) { log(partial.trimEnd()); partial = "" }
            return@runOnUiThread
        }
        val all = partial + text.replace("\r", "")
        val lines = all.split("\n")
        partial = lines.last()
        lines.dropLast(1).filter { it.isNotBlank() && it != ">>> " }.forEach { onLine(it.trim()) }
        // The REPL prompt has no newline after it, so it sits in [partial].
        if (partial.endsWith(">>> ") || partial == ">>>") { atPrompt = true; fw = null }
    }

    private fun onLine(line: String) {
        when {
            line.startsWith("STATE:") -> { PicoState.parse(line)?.let { showState(it) }; return }
            line.startsWith("PONG:") -> {
                val first = fw == null
                fw = line.substringAfter("FW=").trim()
                atPrompt = false
                showFirmware()
                setConnected(true)
                if (first) {
                    log("< $line")
                    log("Slot firmware v$fw is running. Reading its settings…")
                    send("GET:STATE", quiet = true)
                    send("speed ${speedBar.progress + 1}", quiet = true)
                    send("preset list", quiet = true)
                    if (soundEditorOnPico()) { send("SND:CLIPS", quiet = true); send("SND:MAPS", quiet = true) }
                    afterPong.toList().also { afterPong.clear() }.forEach { send(it) }
                    renderSounds()
                    ui.removeCallbacks(poll)
                    ui.postDelayed(poll, POLL_MS)
                }
                return
            }
            line.startsWith("EVT:BTN:") -> {
                val p = line.split(":")
                p.getOrNull(2)?.let { setPill(it, p.getOrNull(3) == "1") }
                return
            }
            line.startsWith("EVT:MODE:") -> { log("< $line"); send("GET:STATE", quiet = true); return }
            line.startsWith("EVT:VOL:") -> { log("< $line"); send("GET:STATE", quiet = true); return }
            line.startsWith("OK:CLIPS:") -> { onPicoClips(line); return }
            line.startsWith("OK:MAPS:") -> { onPicoMaps(line); return }
            line.startsWith("OK:") -> {
                log("< $line")
                if (line.startsWith("OK:MAP=") || line.startsWith("OK:DEL=") || line == "OK:RESETMAP") {
                    ui.removeCallbacks(rereadSounds); ui.postDelayed(rereadSounds, 400)
                }
                when {
                    line == "OK:SAVED" -> toast("Saved to the Pico's flash.")
                    line == "OK:RESET" -> { toast("Factory defaults restored and saved."); pinDraftEdited = false }
                    line == "OK:PINS" -> toast("Pins switched over on the Pico. Save to Pico Flash to keep them.")
                }
                ui.removeCallbacks(refresh)
                ui.postDelayed(refresh, 150)
                return
            }
            line.startsWith("ERR:") -> {
                log("< $line")
                toast(explain(line.removePrefix("ERR:")), long = true)
                if (line.startsWith("ERR:PWM") || line.contains("_PIN")) pinDraftEdited = true
                return
            }
            line.startsWith("REELS ") -> {
                val p = line.split(" ")
                showReels(p.drop(1).take(3).map { it == "1" })
                p.indexOf("SPEED").takeIf { it > 0 }?.let { p.getOrNull(it + 1)?.toIntOrNull() }?.let { pct ->
                    if (speedBar !in dragging) { speedBar.progress = pct - 1; speedLabel.text = "Spin speed · $pct%" }
                }
                return
            }
            line.startsWith("GAME ") -> { showGame(line.split(" ")); return }
            line.startsWith("HELLO picoslot") -> {
                legacyVersion = line.split(" ").getOrNull(2)?.toIntOrNull() ?: 1
                atPrompt = false
                showFirmware()
                if (legacyVersion < 5) log("This Pico runs the older slot program v$legacyVersion. Tap Install controller (Diagnostics tab) to update.")
                return
            }
            line.startsWith("PRESETS") -> {
                line.removePrefix("PRESETS").trim().split(" ").filter { it.isNotBlank() }.mapNotNull { Preset.fromPico(it) }
                    .filter { p -> presets.none { it.name == p.name } }
                    .takeIf { it.isNotEmpty() }?.let { presets.addAll(it); Preset.save(this, presets) }
                showPresets()
                return
            }
            line.startsWith("USES") -> {
                uses.clear()
                line.removePrefix("USES").trim().split(" ").filter { "=" in it }.forEach { kv ->
                    kv.split("=", limit = 2).let { uses[it[0]] = it[1] }
                }
                showPresets()
                return
            }
            line.startsWith("ok ") || line.startsWith("MODE ") || line.startsWith("state:") || line.startsWith("event:") -> return
            line.startsWith(">>>") || line.contains("NameError") -> { atPrompt = true; fw = null }
        }
        log("< $line")
    }

    private val refresh = Runnable { if (fw != null) send("GET:STATE", quiet = true) }

    /** Fills every control from what the Pico reports; a control the user is dragging is left alone. */
    private fun showState(s: PicoState) {
        val firstState = state == null
        state = s
        setConnected(true)
        unsaved.visibility = if (s.dirty) View.VISIBLE else View.GONE
        modeButtons.forEach { (m, b) -> b.setBackgroundResource(if (m == s.mode) R.drawable.bg_button_primary else R.drawable.bg_button_ghost) }
        monitorNote.text = if (s.mode == "DIAG") "Press a cabinet button: its pill lights while it is held."
            else "Switch to Diagnostic Mode (Bench & Play tab) to see button presses here."
        if (s.mode != "DIAG") pills.keys.forEach { setPill(it, false) }
        markChip(s.preset)
        if (briBar !in dragging) { briBar.progress = s.brightness; briLabel.text = "Master brightness · ${s.brightness} / 255 (${s.brightness * 100 / 255}%)" }
        if (!ledCount.hasFocus()) ledCount.setText(s.leds.toString())
        showStopMode(s)
        showSound(s)
        for (r in 0 until 3) showTrim(r, s.trims[r])
        if (!pinDraftEdited) loadPins(s.pins) else refreshPins()
        if (firstState) log("Settings loaded from the Pico: ${s.leds} LEDs, brightness ${s.brightness}, show \"${s.preset}\", ${s.mode.lowercase()} mode.")
    }

    private fun spinSecs(progress: Int) = "%.1f".format(1 + progress * 0.5)

    private fun showStopMode(s: PicoState) {
        val auto = s.stopMode == "AUTO"
        skillStopButton.setBackgroundResource(if (s.stopMode == "SKILL") R.drawable.bg_button_primary else R.drawable.bg_button_ghost)
        autoStopButton.setBackgroundResource(if (auto) R.drawable.bg_button_primary else R.drawable.bg_button_ghost)
        stopModeNote.text = when (s.stopMode) {
            null -> "This Pico's program only has STOP buttons. Tap Install controller (Diagnostics tab) to get Auto stop."
            "AUTO" -> "Auto stop: the lever or MAX BET spins all 3 reels, and they stop by themselves in a random order " +
                "at random times. The STOP buttons do nothing. Tap Save to Pico Flash to keep this after power-off."
            else -> "STOP buttons: press STOP 1, 2 and 3 to stop each reel yourself. Tap Save to Pico Flash to keep this after power-off."
        }
        spinTimeBar.isEnabled = s.stopMode != null && fw != null
        val ms = s.spinMs
        if (ms != null && spinTimeBar !in dragging) {
            spinTimeBar.progress = ((ms - 1000) / 500).coerceIn(0, 18)
            spinTimeLabel.text = "Auto stop spin time · about ${spinSecs(spinTimeBar.progress)} s (varies every spin)"
        }
    }

    private fun showSound(s: PicoState) {
        val on = s.soundOn
        soundToggle.text = when (on) { true -> "Sound: ON (tap to mute)"; false -> "Sound: OFF (tap to turn on)"; null -> "Sound: not in this program" }
        soundToggle.setBackgroundResource(if (on == true) R.drawable.bg_button_primary else R.drawable.bg_button_ghost)
        attractToggle.text = when (s.attractSound) {
            true -> "Attract jingle every 2 min: ON (tap to turn off)"
            false -> "Attract jingle every 2 min: OFF (tap to turn on)"
            null -> "Attract jingle: always on in this program"
        }
        if (soundBar !in dragging) { soundBar.progress = s.volume; soundLabel.text = "Volume · ${s.volume} / 10" }
        soundNote.text = when {
            on == null -> "The Pico runs firmware without sound. Tap Install controller (Diagnostics tab) to add it."
            s.audio == "NOFILES" -> "sound.py isn't on the Pico. Tap Install controller (Diagnostics tab)."
            s.audio == "NOPIN" -> "No sound pin set. Pick one for \"Sound out\" on the Calibration tab (default GP14)."
            s.audio == "OFF" -> "The sound player didn't start on the Pico. See the serial console for the SOUND: line."
            else -> ""
        }
        soundNote.visibility = if (soundNote.text.isEmpty()) View.GONE else View.VISIBLE
    }

    /** "GAME <state> <credits> <bet> <games> <bonus left> <odds> <mode>" */
    private fun showGame(p: List<String>) {
        val bonus = p.getOrNull(5)?.toIntOrNull() ?: 0
        meter.text = "CREDIT %2s   BET %s   GAMES %s%s".format(p.getOrNull(2) ?: "--", p.getOrNull(3) ?: "-",
            p.getOrNull(4) ?: "--", if (bonus > 0) "   ★ BONUS $bonus" else "")
    }

    private fun explain(reason: String): String = when {
        reason == "REEL_BUSY" || reason == "REELS_BUSY" -> "Stop the reels first."
        reason.startsWith("DUPLICATE_PIN") -> "${reason.substringAfter(":")} is already used by another pin."
        reason.startsWith("RESERVED_PIN") -> "${reason.substringAfter(":")} is reserved on the Pico (GP23-GP25)."
        reason.startsWith("PWM_SLICE_SHARED") -> "Servos ${reason.substringAfter(":").replace(",", " and ")} share a PWM slice. Put each servo on a different pair (GP0, GP2, GP4...)."
        reason.startsWith("MISSING_PIN") -> "${reason.substringAfter(":")} needs a pin."
        reason.startsWith("KNOB_NOT_ADC") -> "The volume knob has to be on GP26, GP27 or GP28 (the Pico's analog pins)."
        reason == "BAD_TRIM" -> "That trim isn't valid (needs Min ≤ Stop ≤ Max, 400-2600 µs)."
        reason == "UNKNOWN_PRESET" -> "The Pico doesn't know that light preset."
        reason == "UNKNOWN_CLIP" -> "The Pico doesn't have that sound clip."
        reason == "UNKNOWN_EVENT" -> "This Pico's firmware doesn't know that game moment. Tap Install controller."
        reason == "BUILTIN_CLIP" -> "Built-in sounds can't be deleted from the Pico."
        reason == "UNKNOWN_CMD" -> "The Pico didn't understand that. Is its slot firmware up to date?"
        else -> "The Pico said: $reason"
    }

    // ================================================================ connection

    private fun setConnected(on: Boolean) {
        val ready = on && fw != null
        controls.forEach { it.isEnabled = ready; it.alpha = if (ready) 1f else 0.45f }
        status.text = when {
            !on || link == null -> "Disconnected — Tap to Connect"
            fw == null -> "Connected · checking the slot program…"
            else -> "Connected (FW v$fw • ${uptime(state?.uptimeSec)})"
        }
        dot.background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(getColor(when { ready -> R.color.ok; on -> R.color.warn; else -> R.color.idle }))
        }
        if (!on) unsaved.visibility = View.GONE
    }

    private fun uptime(sec: Long?): String {
        if (sec == null) return "up —"
        val h = sec / 3600; val m = (sec % 3600) / 60
        return if (h > 0) "up ${h}h %02dm".format(m) else "up ${m}m %02ds".format(sec % 60)
    }

    private fun findPico(): UsbDevice? = usb.deviceList.values.firstOrNull { SlotLink.isSerial(it) }

    private fun connect() {
        if (link != null) return
        val device = findPico() ?: run {
            val boot = usb.deviceList.values.any { it.vendorId == 0x2E8A && it.productId in setOf(0x0003, 0x000F) }
            log(if (boot) "The Pico is in BOOTSEL mode. Flash it with Pico Flasher, then replug."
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
                    fw = null; legacyVersion = 0; state = null; atPrompt = false; triedRestart = false; partial = ""
                    setConnected(true)
                    showFirmware()
                    log("Connected. Asking the Pico for its firmware and settings…")
                    ping(300)
                }
            } catch (e: Exception) {
                runOnUiThread { log("Couldn't connect: ${e.message}") }
            }
        }
    }

    /** PING, then work out why if no PONG comes back. */
    private fun ping(delayMs: Long) {
        val id = ++pingId
        ui.postDelayed({
            if (id != pingId || link == null || fw != null || replMode) return@postDelayed
            send("PING", quiet = true)
            ui.postDelayed({ if (id == pingId && link != null && fw == null) noPong() }, 1500)
        }, delayMs)
    }

    private fun noPong() {
        if (replMode) return
        when {
            legacyVersion > 0 -> log("The Pico runs the older slot program v$legacyVersion, which doesn't know this app's commands. " +
                "Tap Install controller on the Diagnostics tab.")
            atPrompt && !triedRestart -> {
                triedRestart = true
                log("The Pico is at the MicroPython >>> prompt, so the slot program isn't running. Starting it…")
                softReset()
            }
            atPrompt -> log("The slot program still isn't running (no main.py?). Tap Install controller on the Diagnostics tab.")
            else -> { send("ping", quiet = true); log("No answer to PING yet. Tap Restart the program, or Install controller if that doesn't help.") }
        }
        showFirmware()
        // Install / restart have to stay usable without the new firmware.
        controls.filterIsInstance<Button>().filter { it.text.startsWith("Install") || it.text.startsWith("Restart") }
            .forEach { it.isEnabled = true; it.alpha = 1f }
    }

    private fun disconnect(reason: String) {
        val l = link ?: return
        link = null
        fw = null; state = null
        picoClips = null; picoMap.clear(); afterPong.clear()
        renderSounds()
        if (replMode) {
            replMode = false
            replButton.text = "🐍 Python mode (>>> prompt)"
            replCtrlC.visibility = View.GONE
            consoleInput.hint = "GET:STATE"
        }
        ui.removeCallbacks(poll)
        worker.execute { l.close() }
        setConnected(false)
        showReels(null)
        showFirmware()
        log(reason)
    }

    private fun send(command: String, quiet: Boolean = false) {
        val l = link ?: return toast("Not connected. Tap the status bar to connect.")
        if (!quiet) log("> $command")
        worker.execute {
            try { l.send(command) } catch (e: Exception) { runOnUiThread { log("Send failed: ${e.message}") } }
        }
    }

    /** Ctrl-C stops whatever runs, Ctrl-D soft-resets MicroPython, which starts main.py again. */
    private fun softReset() {
        val l = link ?: return
        fw = null
        worker.execute {
            runCatching { l.sendRaw(3); Thread.sleep(300); l.sendRaw(3); Thread.sleep(200); l.sendRaw(4) }
                .onFailure { runOnUiThread { log("Restart failed: ${it.message}") } }
        }
        ping(2500)
    }

    // ---- Python mode (MicroPython REPL) ----

    private fun enterRepl() {
        val l = link ?: return toast("Not connected.")
        replMode = true
        pingId++
        ui.removeCallbacks(poll)
        fw = null; state = null; partial = ""
        replButton.text = "↩ Back to slot program"
        replCtrlC.visibility = View.VISIBLE
        consoleInput.hint = ">>> python"
        log("— Python mode: slot program stopped. Type Python and tap Send. —")
        worker.execute { runCatching { l.sendRaw(3); Thread.sleep(200); l.sendRaw(3); Thread.sleep(100); l.sendRaw(13) } }
    }

    private fun sendRepl(line: String) {
        val l = link ?: return toast("Not connected.")
        worker.execute {
            runCatching { l.sendText(line + "\r") }.onFailure { runOnUiThread { log("Send failed: ${it.message}") } }
        }
    }

    private fun exitRepl() {
        replMode = false
        partial = ""
        replButton.text = "🐍 Python mode (>>> prompt)"
        replCtrlC.visibility = View.GONE
        consoleInput.hint = "GET:STATE"
        log("— Back to the slot program —")
        restartProgram()
    }

    private fun restartProgram() {
        log("Restarting the program on the Pico…")
        triedRestart = true
        softReset()
    }

    private fun confirmInstall() {
        confirm("Install the slot controller v$BUNDLED_FW?",
            "This replaces main.py on the Pico with the one-Pico slot program this app carries, and copies sound.py and the " +
                "sfx/ sound clips for the cabinet speaker. Saved settings in config.json are kept. Default servo pins are " +
                "GP0 / GP2 / GP4, sound out is GP14.", "Install") { install() }
    }

    private fun install() {
        val l = link ?: return toast("Not connected.")
        // sound.py and the sfx/ clips go first, main.py last, so a cut-off install never runs a half-written main.py.
        val files = mutableListOf<Pair<String, ByteArray>>()
        files += "sound.py" to assets.open("sound.py").use { it.readBytes() }
        assets.list("sfx").orEmpty().filter { it.endsWith(".wav") }.sorted().forEach { n ->
            files += "sfx/$n" to assets.open("sfx/$n").use { it.readBytes() }
        }
        // main.py is too big for the Pico to compile in RAM, so the build ships it precompiled as slot.mpy and
        // main.py on the Pico is a 4-line loader. A build without slot.mpy (local, no mpy-cross) sends the source.
        val mpy = runCatching { assets.open("slot.mpy").use { it.readBytes() } }.getOrNull()
        if (mpy != null) {
            files += "slot.mpy" to mpy
            files += "main.py" to PICO_LOADER.toByteArray()
        } else {
            files += "main.py" to assets.open("main.py").use { it.readBytes() }
        }
        ui.removeCallbacks(poll)
        log("Installing controller + ${files.size - 2} sound clips (${files.sumOf { it.second.size } / 1024} KB). " +
            "Clips already on the Pico are skipped; the first install takes a minute or two.")
        worker.execute {
            val msg = try {
                var last = -1
                l.installFiles(files) { p ->
                    val pct = (p * 100).toInt() / 10 * 10
                    if (pct != last) { last = pct; runOnUiThread { status.text = "Installing… $pct%" } }
                }
                "Installed. The Pico restarted with slot firmware v$BUNDLED_FW."
            } catch (e: Exception) {
                "Install failed: ${e.message}"
            }
            runOnUiThread {
                log(msg)
                fw = null; legacyVersion = 0; state = null; atPrompt = false; triedRestart = false
                setConnected(link != null)
                ping(2000)
            }
        }
    }

    // ================================================================ Sounds (sound editor)

    private fun soundEditorOnPico() = fw?.let { versionAtLeast(it, "2.2.0") } == true

    private fun versionAtLeast(v: String, min: String): Boolean {
        val a = v.split(".").map { it.filter(Char::isDigit).toIntOrNull() ?: 0 }
        val b = min.split(".").map { it.toIntOrNull() ?: 0 }
        for (i in 0 until maxOf(a.size, b.size)) {
            val x = a.getOrElse(i) { 0 }; val y = b.getOrElse(i) { 0 }
            if (x != y) return x > y
        }
        return true
    }

    private fun buildSounds(box: LinearLayout) {
        card(box, "Sound editor", "Pick the sound for each game moment. 📱 plays it on this phone so you can hear it first, " +
            "🎰 plays it from the cabinet speaker. In the game, sounds always come from the cabinet.").also { c ->
            soundStatus = label("").apply { setTextColor(getColor(R.color.warn)) }
            c.addView(soundStatus, lp(top = 8))
            c.addView(styledButton("＋ Add a sound from this phone", R.drawable.bg_button_primary, 14f) { addSound() },
                LinearLayout.LayoutParams(-1, dp(46)).apply { topMargin = dp(10) })
            c.addView(label("MP3, M4A, OGG, WAV and most other audio files work. You trim it to the part you want " +
                "(up to ${Wav.MAX_SECONDS.toInt()} s) and the app converts it to the cabinet's format (16 kHz mono WAV)."), lp(top = 8))
        }
        card(box, "Game moments", null).also { c ->
            soundEvents = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            c.addView(soundEvents, lp(top = 4))
            c.addView(plainButton("Reset every moment to its built-in sound", 13f) {
                confirm("Reset all sounds?", "Every game moment goes back to its original sound. Your own sounds are kept.", "Reset") {
                    lib.map.clear(); lib.dirty = true; syncBlocked = false; renderSounds(); syncSounds()
                }
            }, LinearLayout.LayoutParams(-1, dp(44)).apply { topMargin = dp(12) })
        }
        card(box, "Your sounds", null).also { c ->
            soundClips = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            c.addView(soundClips, lp(top = 4))
        }
        renderSounds()
    }

    private fun clipLabel(event: String, clip: String): String = when {
        clip.isEmpty() -> "🔇 Silent"
        clip == event -> "Built-in: ${SoundEvents.pretty(clip)}"
        clip.startsWith("c_") -> "★ ${SoundEvents.pretty(clip)}" +
            if (picoClips != null && clip !in picoClips!! && lib.has(clip)) "  (copies to the Pico)" else ""
        else -> "Built-in: ${SoundEvents.pretty(clip)}"
    }

    private fun renderSounds() {
        if (!::soundEvents.isInitialized) return
        soundStatus.text = when {
            link == null -> "Not connected. You can still pick sounds and hear them on the phone; your picks go to the Pico when you connect."
            fw == null -> "Waiting for the slot program…"
            !soundEditorOnPico() -> "This Pico runs firmware v$fw. Tap Install controller (Diagnostics tab) to get v$BUNDLED_FW, which has the sound editor."
            uploading -> "Copying sounds to the Pico…"
            picoClips == null -> "Reading the Pico's sounds…"
            else -> "Pico flash: ${picoFree / 1024} KB free" + if (lib.dirty) " · some picks aren't on the Pico yet" else " · all picks are on the Pico"
        }
        soundStatus.setTextColor(getColor(if (soundEditorOnPico() && picoClips != null && !lib.dirty) R.color.ok else R.color.warn))

        soundEvents.removeAllViews()
        SoundEvents.ALL.forEach { (ev, title) ->
            val clip = lib.clipFor(ev)
            soundEvents.addView(TextView(this).apply {
                text = title; textSize = 13f; setTextColor(getColor(R.color.text))
                typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            }, lp(top = 12))
            val line = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
            line.addView(plainButton(clipLabel(ev, clip), 12f) { chooseClip(ev) }.apply { gravity = Gravity.CENTER_VERTICAL or Gravity.START; setPadding(dp(12), 0, dp(8), 0) },
                LinearLayout.LayoutParams(0, dp(42), 1f))
            line.addView(plainButton("📱", 15f) { playPhone(clip) }, LinearLayout.LayoutParams(dp(48), dp(42)).apply { marginStart = dp(6) })
            line.addView(plainButton("🎰", 15f) { playCabinet(clip) }, LinearLayout.LayoutParams(dp(48), dp(42)).apply { marginStart = dp(6) })
            soundEvents.addView(line, lp(top = 4))
        }

        soundClips.removeAllViews()
        val names = (lib.custom() + (picoClips?.keys?.filter { it.startsWith("c_") } ?: emptyList())).distinct().sorted()
        if (names.isEmpty()) soundClips.addView(label("No sounds of your own yet. Tap \"Add a sound from this phone\"."), lp(top = 6))
        names.forEach { name ->
            val onPhone = lib.has(name)
            val onPico = picoClips?.containsKey(name) == true
            val bytes = if (onPhone) lib.file(name).length().toInt() else picoClips?.get(name) ?: 0
            val used = lib.map.values.count { it == name }
            val where = when {
                onPhone && onPico -> if (name in forceUpload) "phone + Pico (Pico has an older copy)" else "phone + Pico"
                onPhone -> if (picoClips == null) "on this phone" else "phone only"
                else -> "on the Pico only"
            }
            soundClips.addView(TextView(this).apply {
                text = "★ ${SoundEvents.pretty(name)}"; textSize = 14f; setTextColor(getColor(R.color.text))
                typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            }, lp(top = 12))
            soundClips.addView(label("%.2f s · %d KB · %s · used by %d moment%s".format(
                Wav.seconds(maxOf(0, bytes - 44) / 2), (bytes + 1023) / 1024, where, used, if (used == 1) "" else "s")))
            val line = LinearLayout(this)
            line.addView(plainButton("📱 Play", 12f) { playPhone(name) }, LinearLayout.LayoutParams(0, dp(40), 1f))
            line.addView(plainButton("🎰 Play", 12f) { playCabinet(name) }, LinearLayout.LayoutParams(0, dp(40), 1f).apply { marginStart = dp(6) })
            if (onPhone) line.addView(plainButton("✂ Trim", 12f) { retrim(name) }, LinearLayout.LayoutParams(0, dp(40), 1f).apply { marginStart = dp(6) })
            line.addView(plainButton("🗑", 13f) { deleteClip(name, onPico) }, LinearLayout.LayoutParams(dp(48), dp(40)).apply { marginStart = dp(6) })
            soundClips.addView(line, lp(top = 6))
        }
    }

    private fun chooseClip(event: String) {
        val opts = mutableListOf("Built-in: ${SoundEvents.pretty(event)} (original)" to event, "🔇 Silent" to "")
        (lib.custom() + (picoClips?.keys?.filter { it.startsWith("c_") } ?: emptyList())).distinct().sorted()
            .forEach { opts += "★ ${SoundEvents.pretty(it)}" to it }
        SoundEvents.IDS.filter { it != event }.sorted().forEach { opts += "Built-in: ${SoundEvents.pretty(it)}" to it }
        val title = SoundEvents.ALL.first { it.first == event }.second
        AlertDialog.Builder(this).setTitle(title)
            .setItems(opts.map { it.first }.toTypedArray()) { _, i -> setPick(event, opts[i].second) }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun setPick(event: String, clip: String) {
        if (clip == event) lib.map.remove(event) else lib.map[event] = clip
        lib.dirty = true
        syncBlocked = false
        renderSounds()
        syncSounds()
    }

    /** Sends the phone's picks to the Pico: copies any of your sounds it doesn't have yet, then SND:MAP for each change. */
    private fun syncSounds() {
        if (!lib.dirty || link == null || !soundEditorOnPico() || uploading) return
        val clips = picoClips ?: return                       // the SND:CLIPS / SND:MAPS replies call this again
        if (lib.map.entries.removeAll { it.value.startsWith("c_") && !lib.has(it.value) && it.value !in clips }) lib.save()
        val need = lib.map.values.filter { it.startsWith("c_") && lib.has(it) && (it !in clips || it in forceUpload) }.distinct()
        if (need.isNotEmpty()) {
            if (!syncBlocked) uploadClips(need)
            return
        }
        SoundEvents.IDS.forEach { ev ->
            val want = lib.map[ev] ?: ev
            val have = picoMap[ev] ?: ev
            if (want != have) send("SND:MAP:$ev:${want.ifEmpty { "-" }}")
        }
        lib.dirty = false
        renderSounds()
    }

    private val rereadSounds = Runnable { if (soundEditorOnPico()) { send("SND:CLIPS", quiet = true); send("SND:MAPS", quiet = true) } }

    private fun onPicoClips(line: String) {
        val p = line.split(":", limit = 4)
        picoFree = p.getOrNull(2)?.substringAfter("FREE=")?.toLongOrNull() ?: 0
        picoClips = p.getOrNull(3).orEmpty().split(",").filter { "=" in it }
            .associate { it.substringBefore("=") to (it.substringAfter("=").toIntOrNull() ?: 0) }
        renderSounds()
    }

    private fun onPicoMaps(line: String) {
        picoMap.clear()
        line.removePrefix("OK:MAPS:").split(",").filter { "=" in it }.forEach {
            picoMap[it.substringBefore("=")] = it.substringAfter("=").let { c -> if (c == "-") "" else c }
        }
        if (lib.dirty) syncSounds()
        else { lib.map.clear(); lib.map.putAll(picoMap); lib.save() }
        renderSounds()
    }

    /** Copies your sounds to sfx/ on the Pico over the raw REPL (the slot program restarts for a moment). */
    private fun uploadClips(names: List<String>) {
        val l = link ?: return
        val clips = picoClips ?: return
        val files = names.map { "sfx/$it.wav" to lib.bytes(it) }
        val needed = files.sumOf { it.second.size.toLong() } - names.sumOf { (clips[it] ?: 0).toLong() }
        val usable = picoFree - SPARE_BYTES
        if (needed > usable) {
            syncBlocked = true
            AlertDialog.Builder(this).setTitle("Not enough room on the Pico")
                .setMessage("Your sounds need ${needed / 1024} KB, but only ${maxOf(0, usable) / 1024} KB can be used " +
                    "(${picoFree / 1024} KB free, ${SPARE_BYTES / 1024} KB kept spare for settings). Trim them shorter or pick fewer of " +
                    "your own sounds. They still play on the phone.")
                .setPositiveButton("OK", null).show()
            renderSounds()
            return
        }
        uploading = true
        renderSounds()
        ui.removeCallbacks(poll)
        log("Copying ${names.size} sound${if (names.size == 1) "" else "s"} to the Pico (${files.sumOf { it.second.size } / 1024} KB). " +
            "The slot program restarts for a moment…")
        worker.execute {
            val err = try {
                var last = -1
                l.installFiles(files, force = true) { p ->
                    val pct = (p * 100).toInt() / 10 * 10
                    if (pct != last) { last = pct; runOnUiThread { status.text = "Copying sounds… $pct%" } }
                }
                null
            } catch (e: Exception) {
                runCatching { l.sendRaw(2) }      // leave the raw REPL so the restart below works
                e.message ?: "error"
            }
            runOnUiThread {
                uploading = false
                if (err == null) { forceUpload.removeAll(names.toSet()); log("Sounds copied. The slot program is restarting.") }
                else { syncBlocked = true; afterPong.clear(); log("Copying sounds failed: $err"); toast("Copying sounds failed: $err", long = true) }
                fw = null; state = null; atPrompt = false; triedRestart = false; picoClips = null
                setConnected(link != null)
                if (err != null) softReset() else ping(2000)
                renderSounds()
            }
        }
    }

    private fun playPhone(clip: String) {
        if (clip.isEmpty()) return toast("This moment is set to silent.")
        val s = lib.samples(clip) ?: return toast("That sound is only on the Pico, so the phone can't play it. Try 🎰.")
        phone.play(s)
    }

    private fun playCabinet(clip: String) {
        if (clip.isEmpty()) return toast("This moment is set to silent.")
        if (link == null) return toast("Not connected. Tap the status bar to connect.")
        if (!soundEditorOnPico()) return toast("Tap Install controller (Diagnostics tab) first, so the Pico gets firmware v$BUNDLED_FW.")
        if (uploading) return toast("Still copying sounds to the Pico…")
        val clips = picoClips ?: return toast("Still reading the Pico's sounds. Try again in a second.")
        if (clip.startsWith("c_") && (clip !in clips || clip in forceUpload)) {
            if (!lib.has(clip)) return toast("That sound isn't on the Pico.")
            confirm("Copy \"${SoundEvents.pretty(clip)}\" to the Pico?",
                "The slot program restarts for a few seconds while the sound is copied, then the cabinet plays it.", "Copy & play") {
                afterPong += "SND:TEST:$clip"
                syncBlocked = false
                uploadClips(listOf(clip))
            }
            return
        }
        send("SND:TEST:$clip")
    }

    private fun addSound() {
        val pick = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("audio/*")
        try { startActivityForResult(pick, PICK_AUDIO) }
        catch (e: Exception) {
            try { startActivityForResult(Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("audio/*"), PICK_AUDIO) }
            catch (e2: Exception) { toast("This phone has no file picker for audio.") }
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != PICK_AUDIO || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        val base = displayName(uri)?.substringBeforeLast('.') ?: "sound"
        toast("Loading the sound…")
        Thread {
            try {
                val s = AudioImport.load(this, uri)
                runOnUiThread { openTrim(s, SoundLibrary.clipName(base).removePrefix("c_"), "Trim your sound") }
            } catch (e: Exception) {
                runOnUiThread { toast("Couldn't load that sound: ${e.message}", long = true) }
            }
        }.start()
    }

    private fun displayName(uri: Uri): String? = runCatching {
        contentResolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0) else null
        }
    }.getOrNull()

    private fun openTrim(samples: ShortArray, suggested: String, title: String) {
        TrimDialog(this, samples, suggested, title) { name, s ->
            lib.store(name, s)
            if (picoClips?.containsKey(name) == true) forceUpload += name
            toast("Saved \"${SoundEvents.pretty(name)}\" (%.2f s).".format(Wav.seconds(s.size)))
            if (lib.map.containsValue(name)) {
                lib.dirty = true; syncBlocked = false; renderSounds(); syncSounds()
            } else {
                renderSounds()
                val opts = SoundEvents.ALL
                AlertDialog.Builder(this).setTitle("Use \"${SoundEvents.pretty(name)}\" for…")
                    .setItems(opts.map { it.second }.toTypedArray()) { _, i -> setPick(opts[i].first, name) }
                    .setNegativeButton("Not now", null)
                    .show()
            }
        }.show()
    }

    private fun retrim(name: String) {
        val s = lib.samples(name) ?: return toast("Couldn't read that sound.")
        openTrim(s, name.removePrefix("c_"), "Trim \"${SoundEvents.pretty(name)}\"")
    }

    private fun deleteClip(name: String, onPico: Boolean) {
        confirm("Delete \"${SoundEvents.pretty(name)}\"?",
            "It's removed from this phone" + (if (onPico) " and the Pico" else "") +
                ". Game moments that used it go back to their built-in sound.", "Delete") {
            val used = lib.map.containsValue(name)
            lib.delete(name)
            forceUpload.remove(name)
            if (onPico && link != null && soundEditorOnPico()) send("SND:DEL:$name")
            else if (used) lib.dirty = true
            renderSounds()
        }
    }

    // ================================================================ small UI helpers

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun lp(top: Int = 0) = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(top) }

    private fun label(text: String) = TextView(this).apply { this.text = text; textSize = 13f; setTextColor(getColor(R.color.text_dim)) }

    private fun card(parent: LinearLayout, title: String?, body: String?): LinearLayout {
        val c = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundResource(R.drawable.bg_card)
            setPadding(dp(18), dp(16), dp(18), dp(16))
        }
        title?.let {
            c.addView(TextView(this).apply {
                text = it; textSize = 16f; setTextColor(getColor(R.color.text))
                typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            })
        }
        body?.let { c.addView(label(it).apply { setLineSpacing(dp(2).toFloat(), 1f) }, lp(top = 4)) }
        parent.addView(c, lp(top = 14))
        return c
    }

    private fun plainButton(text: String, size: Float = 14f, click: () -> Unit) =
        styledButton(text, R.drawable.bg_button_ghost, size, click)

    private fun styledButton(text: String, bg: Int, size: Float, click: () -> Unit) = Button(this).apply {
        this.text = text
        isAllCaps = false
        textSize = size
        setTextColor(getColor(R.color.text))
        setBackgroundResource(bg)
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        stateListAnimator = null
        minHeight = 0; minimumHeight = 0; minWidth = 0; minimumWidth = 0
        setOnClickListener {
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            click()
        }
    }

    /** Buttons that send one command each, [cols] per row. */
    private fun grid(parent: LinearLayout, items: List<Pair<String, String>>, cols: Int) {
        items.chunked(cols).forEach { chunk ->
            val line = LinearLayout(this)
            chunk.forEachIndexed { i, (label, cmd) ->
                val b = plainButton(label, 13f) { send(cmd) }
                controls += b
                line.addView(b, LinearLayout.LayoutParams(0, dp(44), 1f).apply { if (i > 0) marginStart = dp(6) })
            }
            repeat(cols - chunk.size) { line.addView(View(this), LinearLayout.LayoutParams(0, 0, 1f).apply { marginStart = dp(6) }) }
            parent.addView(line, lp(top = 8))
        }
    }

    /** [send] gets (value, final): a few times a second while dragging, then once with final = true on release. */
    private fun seek(bar: SeekBar, label: (Int) -> String, labelView: TextView, send: (Int, Boolean) -> Unit) {
        labelView.text = label(bar.progress)
        controls += bar
        bar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(s: SeekBar, p: Int, fromUser: Boolean) {
                labelView.text = label(p)
                val now = SystemClock.uptimeMillis()
                if (fromUser && bar !in trimBars.flatten() && now - lastDragSend > 150) { lastDragSend = now; send(p, false) }
            }
            override fun onStartTrackingTouch(s: SeekBar) { dragging += s }
            override fun onStopTrackingTouch(s: SeekBar) { dragging -= s; send(s.progress, true) }
        })
    }

    private fun confirm(title: String, message: String, yes: String, action: () -> Unit) {
        AlertDialog.Builder(this).setTitle(title).setMessage(message)
            .setNegativeButton("Cancel", null)
            .setPositiveButton(yes) { _, _ -> action() }
            .show()
    }

    private fun toast(text: String, long: Boolean = false) =
        Toast.makeText(this, text, if (long) Toast.LENGTH_LONG else Toast.LENGTH_SHORT).show()

    private fun log(text: String) {
        consoleLines.addLast(text)
        while (consoleLines.size > 120) consoleLines.removeFirst()
        if (::console.isInitialized) console.text = consoleLines.joinToString("\n")
    }

    private fun Intent.device(): UsbDevice? =
        if (Build.VERSION.SDK_INT >= 33) getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
        else @Suppress("DEPRECATION") getParcelableExtra(UsbManager.EXTRA_DEVICE)

    companion object {
        private const val ACTION_PERMISSION = "com.picoslot.app.USB_PERMISSION"
        private const val POLL_MS = 3000L
        private const val TRIM_MIN = 400
        private const val TRIM_MAX = 2600
        private val SOUND_CLIPS = listOf(
            "jackpot_siren", "bonus_fanfare", "small_win", "payout_chime", "payout_shower", "near_miss", "loss_tone",
            "reel_start", "reel_tick", "reel_tick2", "reel_stop_1", "reel_stop_2", "reel_stop_3", "reels_stopped",
            "coin_drop", "coin_clink2", "coin_rattle", "tally_coin", "tally_ding", "button_click", "error_beep", "attract_loop")
        private const val PICK_AUDIO = 41
        /** main.py on the Pico: loads the precompiled slot program (slot.mpy). */
        private const val PICO_LOADER = "# Starts the slot program. It is precompiled as slot.mpy, because the ~90 KB source is too big\n" +
            "# for MicroPython to compile in the Pico's RAM. Install it with the Pico Slot app (Install controller).\n" +
            "import gc\ngc.collect()\ntry:\n    import slot\nexcept ValueError as e:\n" +
            "    print(\"SLOT: slot.mpy doesn't fit this MicroPython (%s). Install MicroPython 1.23 or newer.\" % e)\n"
        private const val SPARE_BYTES = 100 * 1024L     // flash left free on the Pico after an upload
        private const val FLASHER_PACKAGE = "com.picoflasher.app"
        private const val FLASHER_ACTION = "com.picoflasher.action.FLASH"
    }
}
