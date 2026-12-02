package com.picoslot.app

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.MotionEvent
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject
import java.io.File
import java.io.IOException
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin

/** The cabinet's sound format: 16 kHz, mono, 16-bit PCM WAV (firmware 2.2.4+; older 8 kHz clips still play). */
object Wav {
    const val RATE = 16000
    const val MAX_SECONDS = 6.0
    const val MAX_SAMPLES = (RATE * MAX_SECONDS).toInt()

    fun bytesFor(samples: Int) = 44 + samples * 2

    fun encode(s: ShortArray): ByteArray {
        val out = ByteArray(bytesFor(s.size))
        fun i32(at: Int, v: Int) { for (k in 0..3) out[at + k] = (v shr (8 * k)).toByte() }
        fun i16(at: Int, v: Int) { out[at] = v.toByte(); out[at + 1] = (v shr 8).toByte() }
        "RIFF".toByteArray().copyInto(out, 0); i32(4, 36 + s.size * 2); "WAVE".toByteArray().copyInto(out, 8)
        "fmt ".toByteArray().copyInto(out, 12); i32(16, 16); i16(20, 1); i16(22, 1); i32(24, RATE); i32(28, RATE * 2)
        i16(32, 2); i16(34, 16)
        "data".toByteArray().copyInto(out, 36); i32(40, s.size * 2)
        for (i in s.indices) i16(44 + i * 2, s[i].toInt())
        return out
    }

    /** 16-bit mono PCM samples of a WAV at [RATE] (older 8 kHz clips are upsampled), or null if it isn't one. */
    fun decode(b: ByteArray): ShortArray? {
        val raw = decodeRaw(b) ?: return null
        val (rate, s) = raw
        if (rate == RATE || rate <= 0 || s.isEmpty()) return s
        val n = (s.size.toLong() * RATE / rate).toInt()
        return ShortArray(n) { i ->
            val x = i.toDouble() * rate / RATE; val j = x.toInt(); val f = x - j
            val a = s[min(j, s.size - 1)].toInt(); val c = s[min(j + 1, s.size - 1)].toInt()
            (a + (c - a) * f).roundToInt().toShort()
        }
    }

    /** (sample rate, samples) of a 16-bit mono PCM WAV. */
    private fun decodeRaw(b: ByteArray): Pair<Int, ShortArray>? {
        fun u32(at: Int) = (b[at].toInt() and 255) or ((b[at + 1].toInt() and 255) shl 8) or
            ((b[at + 2].toInt() and 255) shl 16) or ((b[at + 3].toInt() and 255) shl 24)
        if (b.size < 12 || String(b, 0, 4) != "RIFF" || String(b, 8, 4) != "WAVE") return null
        var p = 12
        var rate = RATE
        while (p + 8 <= b.size) {
            val id = String(b, p, 4); val size = u32(p + 4)
            if (id == "fmt " && p + 16 <= b.size) rate = u32(p + 12)
            if (id == "data") {
                val n = min(size, b.size - p - 8) / 2
                return rate to ShortArray(n) { ((b[p + 8 + it * 2].toInt() and 255) or (b[p + 9 + it * 2].toInt() shl 8)).toShort() }
            }
            p += 8 + size + (size and 1)
        }
        return null
    }

    fun seconds(samples: Int) = samples / RATE.toDouble()
}

/** Any audio file Android can open (MP3, M4A/AAC, OGG, FLAC, WAV ...) -> 16 kHz mono 16-bit samples. */
object AudioImport {
    const val MAX_SOURCE_SECONDS = 300          // only the first 5 minutes are loaded, to keep memory small

    fun load(ctx: Context, uri: Uri): ShortArray {
        val ex = MediaExtractor()
        ex.setDataSource(ctx, uri, null)
        val track = (0 until ex.trackCount).firstOrNull {
            ex.getTrackFormat(it).getString(MediaFormat.KEY_MIME)?.startsWith("audio/") == true
        } ?: throw IOException("That file has no sound in it.")
        ex.selectTrack(track)
        val fmt = ex.getTrackFormat(track)
        val codec = MediaCodec.createDecoderByType(fmt.getString(MediaFormat.KEY_MIME)!!)
        codec.configure(fmt, null, null, 0)
        codec.start()
        var rate = fmt.getInteger(MediaFormat.KEY_SAMPLE_RATE)
        var chans = fmt.getInteger(MediaFormat.KEY_CHANNEL_COUNT)
        var float = false
        var rs: Resampler? = null
        val out = ShortOut()
        val info = MediaCodec.BufferInfo()
        var inDone = false
        try {
            while (true) {
                if (!inDone) {
                    val i = codec.dequeueInputBuffer(10_000)
                    if (i >= 0) {
                        val n = ex.readSampleData(codec.getInputBuffer(i)!!, 0)
                        if (n < 0) { codec.queueInputBuffer(i, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM); inDone = true }
                        else { codec.queueInputBuffer(i, 0, n, ex.sampleTime, 0); ex.advance() }
                    }
                }
                val o = codec.dequeueOutputBuffer(info, 10_000)
                if (o == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    val f = codec.outputFormat
                    rate = f.getInteger(MediaFormat.KEY_SAMPLE_RATE)
                    chans = f.getInteger(MediaFormat.KEY_CHANNEL_COUNT)
                    if (Build.VERSION.SDK_INT >= 24 && f.containsKey(MediaFormat.KEY_PCM_ENCODING))
                        float = f.getInteger(MediaFormat.KEY_PCM_ENCODING) == AudioFormat.ENCODING_PCM_FLOAT
                } else if (o >= 0) {
                    val buf = codec.getOutputBuffer(o)!!
                    buf.position(info.offset); buf.limit(info.offset + info.size)
                    val r = rs ?: Resampler(rate, out).also { rs = it }
                    val frames: Int
                    val mono: FloatArray
                    if (float) {
                        val fb = buf.order(java.nio.ByteOrder.nativeOrder()).asFloatBuffer()
                        frames = fb.remaining() / chans
                        mono = FloatArray(frames) { f -> var s = 0f; for (c in 0 until chans) s += fb.get(f * chans + c); s / chans * 32767f }
                    } else {
                        val sb = buf.order(java.nio.ByteOrder.nativeOrder()).asShortBuffer()
                        frames = sb.remaining() / chans
                        mono = FloatArray(frames) { f -> var s = 0f; for (c in 0 until chans) s += sb.get(f * chans + c); s / chans }
                    }
                    r.feed(mono, frames)
                    codec.releaseOutputBuffer(o, false)
                    if (out.size >= MAX_SOURCE_SECONDS * Wav.RATE) break
                    if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) break
                }
            }
            rs?.finish()
        } finally {
            runCatching { codec.stop() }; codec.release(); ex.release()
        }
        if (out.size == 0) throw IOException("Couldn't read any sound from that file.")
        return out.toArray(MAX_SOURCE_SECONDS * Wav.RATE)
    }

    class ShortOut {
        var a = ShortArray(Wav.RATE * 10); var size = 0
        fun add(v: Float) {
            if (size == a.size) a = a.copyOf(a.size * 2)
            a[size++] = v.coerceIn(-32768f, 32767f).roundToInt().toShort()
        }
        fun toArray(limit: Int) = a.copyOf(min(size, limit))
    }

    /** Streaming low-pass (windowed sinc, cut at 0.45 x the cabinet rate) + linear interpolation to [Wav.RATE]. */
    class Resampler(private val rate: Int, private val out: ShortOut) {
        private val half = 32
        private val h: FloatArray
        private var buf = FloatArray(16384)
        private var n = 0          // samples in buf
        private var base = 0L      // absolute index of buf[0]
        private var pos = 0.0      // absolute input position of the next output sample
        private val step = rate / Wav.RATE.toDouble()

        init {
            val fc = min(Wav.RATE * 0.45, rate * 0.45) / rate
            h = FloatArray(2 * half + 1) { k ->
                val x = (k - half).toDouble()
                val sinc = if (x == 0.0) 2 * fc else sin(2 * PI * fc * x) / (PI * x)
                val w = 0.42 - 0.5 * cos(2 * PI * k / (2 * half)) + 0.08 * cos(4 * PI * k / (2 * half))
                (sinc * w).toFloat()
            }
            val sum = h.sum(); for (k in h.indices) h[k] /= sum
        }

        private fun at(i: Long): Float {
            var s = 0f
            for (k in -half..half) {
                val j = i + k - base
                if (j >= 0 && j < n) s += buf[j.toInt()] * h[k + half]
            }
            return s
        }

        fun feed(x: FloatArray, count: Int) {
            if (n + count > buf.size) buf = buf.copyOf(max(buf.size * 2, n + count))
            x.copyInto(buf, n, 0, count); n += count
            if (rate == Wav.RATE) {                    // already at the cabinet rate: just copy
                for (i in 0 until n) out.add(buf[i])
                base += n; n = 0; return
            }
            while (floor(pos).toLong() + 1 + half < base + n) {
                val i = floor(pos).toLong(); val f = (pos - i).toFloat()
                out.add(at(i) * (1 - f) + at(i + 1) * f)
                pos += step
            }
            val drop = (floor(pos).toLong() - half - 1 - base).toInt()
            if (drop > 0) { buf.copyInto(buf, 0, drop, n); n -= drop; base += drop }
        }

        fun finish() { if (rate != Wav.RATE) feed(FloatArray(half + 2), half + 2) }
    }
}

/** Plays cabinet-rate clips through the phone speaker (preview only: in the game, sound comes from the cabinet). */
class PhonePlayer {
    private var track: AudioTrack? = null
    private var length = 0
    private var offset = 0

    fun play(s: ShortArray, from: Int = 0, to: Int = s.size) {
        stop()
        val n = to - from
        if (n <= 0) return
        val t = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(Wav.RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
            .setTransferMode(AudioTrack.MODE_STATIC)
            .setBufferSizeInBytes(max(n * 2, 1024))
            .build()
        t.write(s, from, n)
        t.play()
        track = t; length = n; offset = from
    }

    /** Sample index being played, or -1 when nothing plays. */
    fun position(): Int {
        val t = track ?: return -1
        val p = t.playbackHeadPosition
        if (t.playState != AudioTrack.PLAYSTATE_PLAYING || p >= length) return -1
        return offset + p
    }

    fun stop() {
        track?.let { runCatching { it.stop() }; it.release() }
        track = null
    }
}

/** Every game moment that makes a sound, named after its built-in clip (the firmware's event id). */
object SoundEvents {
    val ALL = listOf(
        "coin_drop" to "Coin in (first credit)",
        "coin_clink2" to "Coin in (more credits)",
        "coin_rattle" to "Several coins in (MAX BET)",
        "button_click" to "Button click (odds, reset, volume)",
        "error_beep" to "Error beep (lever with no bet)",
        "reel_start" to "Reels start spinning",
        "reel_tick" to "Spinning tick (repeats)",
        "reel_tick2" to "Reach tick, last reel (repeats)",
        "reel_stop_1" to "Reel 1 stops",
        "reel_stop_2" to "Reel 2 stops",
        "reel_stop_3" to "Reel 3 stops",
        "reels_stopped" to "All reels stopped (Diagnostic mode)",
        "small_win" to "Small win",
        "payout_chime" to "Bonus game win",
        "bonus_fanfare" to "Regular bonus",
        "jackpot_siren" to "Big bonus (jackpot)",
        "near_miss" to "Near miss (two the same)",
        "loss_tone" to "Loss",
        "payout_shower" to "Payout (cash out, full meter)",
        "attract_loop" to "Attract jingle (idle)")
    val IDS = ALL.map { it.first }
    fun pretty(clip: String) = if (clip.startsWith("c_")) clip.removePrefix("c_") else clip.replace('_', ' ')
}

/**
 * The phone's side of the sound editor: your own clips (files/clips/c_<name>.wav) and the
 * event -> clip picks. The Pico keeps its own copy in sounds.json; [dirty] = picks not sent yet.
 */
class SoundLibrary(private val ctx: Context) {
    private val dir = File(ctx.filesDir, "clips").apply { mkdirs() }
    private val prefs = ctx.getSharedPreferences("sounds", Context.MODE_PRIVATE)
    val map = mutableMapOf<String, String>()     // event -> clip ("" = silent); missing = built-in
    var dirty = false
        set(v) { field = v; save() }

    init {
        runCatching {
            val o = JSONObject(prefs.getString("map", "{}")!!)
            o.keys().forEach { map[it] = o.getString(it) }
        }
        dirty = prefs.getBoolean("dirty", false)
    }

    fun save() { prefs.edit().putString("map", JSONObject(map as Map<*, *>).toString()).putBoolean("dirty", dirty).apply() }

    fun clipFor(event: String) = map[event] ?: event
    fun custom(): List<String> = dir.list().orEmpty().filter { it.endsWith(".wav") }.map { it.removeSuffix(".wav") }.sorted()
    fun file(name: String) = File(dir, "$name.wav")
    fun has(name: String) = file(name).exists()
    fun bytes(name: String): ByteArray = file(name).readBytes()

    fun samples(name: String): ShortArray? =
        if (name.startsWith("c_")) (if (has(name)) Wav.decode(bytes(name)) else null)
        else runCatching { Wav.decode(ctx.assets.open("sfx/$name.wav").use { it.readBytes() }) }.getOrNull()

    fun store(name: String, s: ShortArray) { file(name).writeBytes(Wav.encode(s)) }

    fun delete(name: String) {
        file(name).delete()
        map.entries.removeAll { it.value == name }
        save()
    }

    companion object {
        /** "My Coin!" -> "c_my_coin" (the Pico's clip names: a-z 0-9 _, 28 characters at most). */
        fun clipName(raw: String): String {
            val s = raw.trim().lowercase().replace(Regex("[^a-z0-9]+"), "_").trim('_').take(26).trimEnd('_')
            return "c_" + s.ifEmpty { "sound" }
        }
    }
}

/** Waveform with a start and an end handle. Drag a handle, or drag inside the selection to slide it. */
class WaveformView(context: Context) : View(context) {
    var samples = ShortArray(0)
        set(v) { field = v; viewStart = 0; viewEnd = max(1, v.size); invalidate() }
    var selStart = 0
    var selEnd = 0
    var playhead = -1
        set(v) { if (field != v) { field = v; invalidate() } }
    var onChange: () -> Unit = {}
    var viewStart = 0
    var viewEnd = 1

    private val d = resources.displayMetrics.density
    private val wave = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = context.getColor(R.color.text_dim) }
    private val waveSel = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = context.getColor(R.color.ok) }
    private val shade = Paint().apply { color = 0x33FFFFFF }
    private val handle = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = context.getColor(R.color.accent); strokeWidth = 3 * d }
    private val head = Paint().apply { color = context.getColor(R.color.warn); strokeWidth = 2 * d }
    private val grid = Paint().apply { color = context.getColor(R.color.card_stroke); strokeWidth = d }

    private fun xOf(i: Int) = (i - viewStart).toFloat() / (viewEnd - viewStart) * width
    private fun iOf(x: Float) = (viewStart + x / width * (viewEnd - viewStart)).roundToInt().coerceIn(0, samples.size)

    override fun onMeasure(w: Int, h: Int) = setMeasuredDimension(MeasureSpec.getSize(w), (150 * d).toInt())

    override fun onDraw(c: Canvas) {
        val mid = height / 2f
        c.drawLine(0f, mid, width.toFloat(), mid, grid)
        val span = viewEnd - viewStart
        if (samples.isEmpty() || span <= 0) return
        val sx = xOf(selStart); val ex = xOf(selEnd)
        c.drawRect(sx, 0f, ex, height.toFloat(), shade)
        for (x in 0 until width) {
            val a = viewStart + (x.toLong() * span / width).toInt()
            val b = min(samples.size, max(a + 1, viewStart + ((x + 1).toLong() * span / width).toInt()))
            if (a >= samples.size) break
            var lo = 0; var hi = 0
            for (i in a until b) { val v = samples[i].toInt(); if (v < lo) lo = v; if (v > hi) hi = v }
            val p = if (a in selStart until selEnd) waveSel else wave
            c.drawRect(x.toFloat(), mid - hi / 32768f * mid, x + 1f, mid - lo / 32768f * mid + 1, p)
        }
        c.drawLine(sx, 0f, sx, height.toFloat(), handle); c.drawCircle(sx, height - 10 * d, 9 * d, handle)
        c.drawLine(ex, 0f, ex, height.toFloat(), handle); c.drawCircle(ex, height - 10 * d, 9 * d, handle)
        if (playhead >= 0) xOf(playhead).let { c.drawLine(it, 0f, it, height.toFloat(), head) }
    }

    private var grab = 0          // 1 start, 2 end, 3 whole selection
    private var grabAt = 0
    private var grabSel = 0

    override fun onTouchEvent(e: MotionEvent): Boolean {
        val i = iOf(e.x)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                parent.requestDisallowInterceptTouchEvent(true)
                val ds = abs(e.x - xOf(selStart)); val de = abs(e.x - xOf(selEnd))
                grab = when {
                    min(ds, de) < 28 * d -> if (ds <= de) 1 else 2
                    i in selStart..selEnd -> 3
                    ds <= de -> 1
                    else -> 2
                }
                grabAt = i; grabSel = selStart
                move(i)
            }
            MotionEvent.ACTION_MOVE -> move(i)
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> parent.requestDisallowInterceptTouchEvent(false)
        }
        return true
    }

    private fun move(i: Int) {
        val minLen = Wav.RATE / 20
        when (grab) {
            1 -> { selStart = i.coerceIn(0, max(0, samples.size - minLen)); if (selEnd - selStart < minLen) selEnd = selStart + minLen
                   if (selEnd - selStart > Wav.MAX_SAMPLES) selEnd = selStart + Wav.MAX_SAMPLES }
            2 -> { selEnd = i.coerceIn(min(minLen, samples.size), samples.size); if (selEnd - selStart < minLen) selStart = max(0, selEnd - minLen)
                   if (selEnd - selStart > Wav.MAX_SAMPLES) selStart = selEnd - Wav.MAX_SAMPLES }
            3 -> { val len = selEnd - selStart; selStart = (grabSel + i - grabAt).coerceIn(0, samples.size - len); selEnd = selStart + len }
        }
        invalidate(); onChange()
    }

    fun zoomToSelection() {
        val len = selEnd - selStart; val pad = max(len / 2, Wav.RATE / 4)
        viewStart = max(0, selStart - pad); viewEnd = min(samples.size, selEnd + pad); invalidate()
    }

    fun showAll() { viewStart = 0; viewEnd = max(1, samples.size); invalidate() }
}

/**
 * Trim screen: pick the part of a sound to keep (up to 6 s), hear it on the phone, name it and save.
 * [onSave] gets the clip name (c_...) and the samples (at Wav.RATE) to keep.
 */
class TrimDialog(private val a: Activity, private val source: ShortArray, private val suggested: String,
                 private val title: String, private val onSave: (String, ShortArray) -> Unit) {
    private fun dp(v: Int) = (v * a.resources.displayMetrics.density).toInt()
    private val player = PhonePlayer()
    private val ui = Handler(Looper.getMainLooper())
    private val wave = WaveformView(a)
    private val info = TextView(a)

    private fun ghost(label: String, click: () -> Unit) = Button(a).apply {
        text = label; isAllCaps = false; textSize = 12f; setTextColor(a.getColor(R.color.text))
        setBackgroundResource(R.drawable.bg_button_ghost); stateListAnimator = null; minHeight = 0; minimumHeight = 0
        minWidth = 0; minimumWidth = 0
        setOnClickListener { click() }
    }

    private fun row(vararg items: Pair<String, () -> Unit>) = LinearLayout(a).apply {
        items.forEachIndexed { i, (t, f) ->
            addView(ghost(t, f), LinearLayout.LayoutParams(0, dp(40), 1f).apply { if (i > 0) marginStart = dp(6); topMargin = dp(8) })
        }
    }

    private fun sec(i: Int) = "%.2f s".format(Wav.seconds(i))

    private fun refresh() {
        val len = wave.selEnd - wave.selStart
        info.text = "Keep ${sec(wave.selStart)} to ${sec(wave.selEnd)}  ·  ${sec(len)}  ·  ${(Wav.bytesFor(len) + 1023) / 1024} KB on the Pico\n" +
            "Whole sound: ${sec(source.size)}. You can keep up to ${Wav.MAX_SECONDS.toInt()} s."
    }

    private val tick = object : Runnable {
        override fun run() {
            val p = player.position()
            wave.playhead = p
            if (p >= 0) ui.postDelayed(this, 30)
        }
    }

    private fun nudge(which: Int, by: Int) {
        val minLen = Wav.RATE / 20
        if (which == 1) wave.selStart = (wave.selStart + by).coerceIn(0, wave.selEnd - minLen)
        else wave.selEnd = (wave.selEnd + by).coerceIn(wave.selStart + minLen, min(source.size, wave.selStart + Wav.MAX_SAMPLES))
        wave.invalidate(); refresh()
    }

    fun show() {
        val col = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(8), dp(20), 0) }
        wave.samples = source
        wave.selStart = 0
        wave.selEnd = min(source.size, Wav.MAX_SAMPLES)
        wave.onChange = { refresh() }
        col.addView(TextView(a).apply {
            text = "Drag the pink handles to choose the part to keep, or drag the middle to slide it. Only the green part is saved."
            textSize = 12f; setTextColor(a.getColor(R.color.text_dim)); setPadding(0, 0, 0, dp(8))
        })
        col.addView(wave)
        info.textSize = 12f; info.setTextColor(a.getColor(R.color.text)); info.setPadding(0, dp(8), 0, 0)
        col.addView(info)
        val step = Wav.RATE / 20     // 0.05 s
        col.addView(row("◀ Start" to { nudge(1, -step) }, "Start ▶" to { nudge(1, step) },
            "◀ End" to { nudge(2, -step) }, "End ▶" to { nudge(2, step) }))
        col.addView(row("🔍 Zoom in" to { wave.zoomToSelection() }, "Show all" to { wave.showAll() }))
        col.addView(row("▶ Play selection" to { player.play(source, wave.selStart, wave.selEnd); ui.post(tick) },
            "▶ Play all" to { player.play(source); ui.post(tick) }, "■" to { player.stop(); wave.playhead = -1 }))

        val normalize = CheckBox(a).apply {
            text = "Make it as loud as the built-in sounds"; isChecked = true; textSize = 13f; setTextColor(a.getColor(R.color.text))
        }
        col.addView(normalize, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        col.addView(TextView(a).apply {
            text = "Name"; textSize = 11f; letterSpacing = 0.18f; isAllCaps = true
            setTextColor(a.getColor(R.color.text_dim)); setPadding(0, dp(12), 0, dp(6))
        })
        val name = EditText(a).apply {
            setText(suggested); hint = "e.g. my_coin"; isSingleLine = true
            setTextColor(a.getColor(R.color.text)); setHintTextColor(a.getColor(R.color.text_dim))
            setBackgroundResource(R.drawable.bg_field); setPadding(dp(12), 0, dp(12), 0)
        }
        col.addView(name, LinearLayout.LayoutParams(-1, dp(44)))
        refresh()

        val dialog = AlertDialog.Builder(a)
            .setTitle(title)
            .setView(ScrollView(a).apply { addView(col) })
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Save sound", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val keep = source.copyOfRange(wave.selStart, wave.selEnd)
                if (keep.size > Wav.MAX_SAMPLES) return@setOnClickListener
                onSave(SoundLibrary.clipName(name.text.toString()), finish(keep, normalize.isChecked))
                dialog.dismiss()
            }
        }
        dialog.setOnDismissListener { player.stop(); ui.removeCallbacks(tick) }
        dialog.show()
    }

    companion object {
        /** Optional peak normalise (to about -1 dB, at most 8x louder), then 5 ms fades so the ends don't click. */
        fun finish(s: ShortArray, normalize: Boolean): ShortArray {
            val peak = s.maxOfOrNull { abs(it.toInt()) } ?: 0
            val gain = if (normalize && peak > 0) min(8.0, 29000.0 / peak) else 1.0
            val fade = min(Wav.RATE / 200, s.size / 2)
            return ShortArray(s.size) { i ->
                var g = gain
                if (i < fade) g *= i / fade.toDouble()
                if (i >= s.size - fade) g *= (s.size - 1 - i) / fade.toDouble()
                (s[i] * g).roundToInt().coerceIn(-32768, 32767).toShort()
            }
        }
    }
}
