package com.picoslot.app

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.drawable.GradientDrawable
import android.os.SystemClock
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min

/** A custom LED pattern: the same (type, speed, 3 colours) the Pico's p_custom() draws. */
data class Preset(val name: String, val type: String, val speed: Int, val colors: IntArray) {
    private fun hex(c: Int) = "%06x".format(c and 0xFFFFFF)
    fun args() = "$type $speed ${colors.joinToString(" ") { hex(it) }}"
    fun toJson(): JSONObject = JSONObject().put("name", name).put("type", type).put("speed", speed)
        .put("colors", JSONArray(colors.map { hex(it) }))

    companion object {
        val TYPES = listOf("solid", "breathe", "chase", "comet", "strobe", "rainbow", "sparkle", "wipe", "gradient")
        /** Light states a preset can replace on the Pico ("preset use SLOT NAME"). */
        val SLOTS = listOf(
            "attract" to "Attract (no credits)", "idle" to "Idle (credits waiting)", "bet" to "Bet",
            "spin" to "Reels spinning", "reach" to "Reach (bonus tension)", "win" to "Win",
            "reg" to "Regular bonus", "big" to "Big bonus", "bonus" to "Bonus games", "loss" to "Loss")

        fun fromJson(o: JSONObject): Preset? = runCatching {
            val a = o.getJSONArray("colors")
            Preset(o.getString("name"), o.getString("type"), o.getInt("speed"),
                IntArray(3) { 0xFF000000.toInt() or a.getString(it).toInt(16) })
        }.getOrNull()

        /** "name:type:speed:rrggbb:rrggbb:rrggbb" from the Pico's PRESETS line. */
        fun fromPico(s: String): Preset? = runCatching {
            val p = s.split(":")
            Preset(p[0], p[1], p[2].toInt(), IntArray(3) { 0xFF000000.toInt() or p[3 + it].toInt(16) })
        }.getOrNull()

        fun load(ctx: Context): MutableList<Preset> {
            val s = ctx.getSharedPreferences("settings", Context.MODE_PRIVATE).getString("presets", "[]") ?: "[]"
            val a = runCatching { JSONArray(s) }.getOrDefault(JSONArray())
            return (0 until a.length()).mapNotNull { fromJson(a.getJSONObject(it)) }.toMutableList()
        }

        fun save(ctx: Context, list: List<Preset>) {
            ctx.getSharedPreferences("settings", Context.MODE_PRIVATE).edit()
                .putString("presets", JSONArray(list.map { it.toJson() }).toString()).apply()
        }
    }
}

/** Animated preview of a preset on a ring of "LEDs", using the same maths as the Pico. */
class PatternPreview(context: Context) : View(context) {
    var preset = Preset("new", "chase", 50, intArrayOf(Color.RED, 0xFFFFAA00.toInt(), Color.WHITE))
        set(value) { field = value; t0 = SystemClock.uptimeMillis() }
    private val n = 60
    private val buf = Array(n) { intArrayOf(0, 0, 0) }
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private var t0 = SystemClock.uptimeMillis()
    private var seed = 12345L

    private fun rnd(m: Int): Int { seed = (seed * 1103515245 + 12345) and 0x7FFFFFFFL; return (seed % m).toInt() }
    private fun rgb(c: Int) = intArrayOf(Color.red(c), Color.green(c), Color.blue(c))
    private fun fill(c: IntArray) = buf.forEach { c.copyInto(it) }
    private fun scale(c: IntArray, k: Double) = IntArray(3) { min(255, (c[it] * k).toInt()) }
    private fun fade(k: Double) = buf.forEach { for (j in 0..2) it[j] = (it[j] * k).toInt() }
    private fun wheel(p0: Int): IntArray {
        var p = p0 and 255
        if (p < 85) return intArrayOf(255 - p * 3, p * 3, 0)
        if (p < 170) { p -= 85; return intArrayOf(0, 255 - p * 3, p * 3) }
        p -= 170; return intArrayOf(p * 3, 0, 255 - p * 3)
    }

    private fun frame(t: Long) {
        val c = preset.colors.map { rgb(it) }
        val v = 0.2 + preset.speed / 25.0
        when (preset.type) {
            "solid" -> fill(c[0])
            "breathe" -> {
                val per = (4000 / v).toLong()
                val k = (1 - cos(2 * PI * (t % per) / per)) / 2
                fill(scale(c[((t / per) % 3).toInt()], 0.05 + 0.95 * k))
            }
            "chase" -> { val off = (t * v / 40).toInt(); for (i in 0 until n) c[((i + off) / 3) % 3].copyInto(buf[i]) }
            "comet" -> {
                fade(0.8); val pos = (t * v / 20).toInt()
                for (k in 0..2) c[k].copyInto(buf[(pos + k * n / 3) % n])
            }
            "strobe" -> { val ph = ((t / ((400 / v).toInt() + 40)) % 6).toInt(); fill(if (ph % 2 == 0) c[ph / 2] else intArrayOf(0, 0, 0)) }
            "rainbow" -> { val off = (t * v / 8).toInt(); for (i in 0 until n) wheel(i * 256 / n + off).copyInto(buf[i]) }
            "sparkle" -> { fade(0.85); repeat(1 + preset.speed / 25) { c[rnd(3)].copyInto(buf[rnd(n)]) } }
            "wipe" -> {
                val per = (3000 / v).toLong(); val ph = ((t / per) % 3).toInt(); val edge = ((t % per) * n / per).toInt()
                for (i in 0 until n) (if (i < edge) c[ph] else c[(ph + 2) % 3]).copyInto(buf[i])
            }
            else -> {
                val off = t * v / 30
                for (i in 0 until n) {
                    val x = ((i + off) * 3 / n) % 3; val j = x.toInt(); val k = x - j
                    val a = c[j]; val b = c[(j + 1) % 3]
                    for (q in 0..2) buf[i][q] = (a[q] + (b[q] - a[q]) * k).toInt()
                }
            }
        }
    }

    override fun onDraw(canvas: Canvas) {
        frame(SystemClock.uptimeMillis() - t0)
        val r = min(width / (n * 1.0f), height.toFloat()) * 0.42f
        val step = width / n.toFloat()
        for (i in 0 until n) {
            val b = buf[i]
            paint.color = Color.rgb(max(25, b[0]), max(25, b[1]), max(25, b[2]))
            if (b[0] + b[1] + b[2] < 30) paint.color = 0xFF1C1F28.toInt()
            canvas.drawCircle(step * (i + 0.5f), height / 2f, r, paint)
        }
        postInvalidateOnAnimation()
    }

    override fun onMeasure(w: Int, h: Int) {
        setMeasuredDimension(MeasureSpec.getSize(w), (18 * resources.displayMetrics.density).toInt())
    }
}

/** Dialog to make or change a preset. [onTry] previews on the Pico, [onSave] stores and sends it. */
class PatternEditor(private val a: Activity, private val start: Preset?, private val onTry: (Preset) -> Unit,
                    private val onSave: (Preset) -> Unit) {
    private fun dp(v: Int) = (v * a.resources.displayMetrics.density).toInt()
    private var type = start?.type ?: "chase"
    private var speed = start?.speed ?: 50
    private val colors = start?.colors?.copyOf() ?: intArrayOf(0xFFFF2000.toInt(), 0xFFFFAA00.toInt(), Color.WHITE)
    private val preview = PatternPreview(a)
    private val typeButtons = mutableMapOf<String, Button>()
    private val swatches = arrayOfNulls<Button>(3)
    private val name = EditText(a)

    private fun current() = Preset(
        name.text.toString().trim().lowercase().replace(Regex("[^a-z0-9_]"), "_").take(16).ifEmpty { "my_pattern" },
        type, speed, colors.copyOf())

    private fun refresh() {
        preview.preset = current()
        typeButtons.forEach { (t, b) -> b.alpha = if (t == type) 1f else 0.5f; b.isSelected = t == type }
        swatches.forEachIndexed { i, b -> b?.background = GradientDrawable().apply { cornerRadius = dp(10).toFloat(); setColor(colors[i]) } }
    }

    private fun ghost(label: String, click: () -> Unit) = Button(a).apply {
        text = label; isAllCaps = false; textSize = 12f; setTextColor(a.getColor(R.color.text))
        setBackgroundResource(R.drawable.bg_button_ghost); stateListAnimator = null; minHeight = 0; minimumHeight = 0
        setOnClickListener { click() }
    }

    private fun label(text: String) = TextView(a).apply {
        this.text = text; textSize = 11f; letterSpacing = 0.18f; isAllCaps = true
        setTextColor(a.getColor(R.color.text_dim)); setPadding(0, dp(14), 0, dp(6))
    }

    fun show() {
        val col = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(8), dp(20), 0) }
        col.addView(preview)
        col.addView(label("Name"))
        name.setText(start?.name ?: "")
        name.hint = "e.g. fire_chase"
        name.setTextColor(a.getColor(R.color.text)); name.setHintTextColor(a.getColor(R.color.text_dim))
        name.setBackgroundResource(R.drawable.bg_field); name.setPadding(dp(12), 0, dp(12), 0); name.isSingleLine = true
        col.addView(name, LinearLayout.LayoutParams(-1, dp(44)))

        col.addView(label("Animation"))
        Preset.TYPES.chunked(3).forEach { row ->
            val line = LinearLayout(a)
            row.forEachIndexed { i, t ->
                val b = ghost(t.replaceFirstChar { it.uppercase() }) { type = t; refresh() }
                typeButtons[t] = b
                line.addView(b, LinearLayout.LayoutParams(0, dp(40), 1f).apply { if (i > 0) marginStart = dp(6); topMargin = dp(6) })
            }
            col.addView(line)
        }

        val speedLabel = label("Speed · $speed")
        col.addView(speedLabel)
        col.addView(SeekBar(a).apply {
            max = 99; progress = speed - 1
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(s: SeekBar, p: Int, f: Boolean) { speed = p + 1; speedLabel.text = "Speed · $speed"; refresh() }
                override fun onStartTrackingTouch(s: SeekBar) {}
                override fun onStopTrackingTouch(s: SeekBar) {}
            })
        })

        col.addView(label("Colours (tap to change)"))
        val sw = LinearLayout(a)
        for (i in 0..2) {
            val b = Button(a).apply { stateListAnimator = null; setOnClickListener { pickColor(i) } }
            swatches[i] = b
            sw.addView(b, LinearLayout.LayoutParams(0, dp(44), 1f).apply { if (i > 0) marginStart = dp(8) })
        }
        col.addView(sw)
        col.addView(TextView(a).apply {
            text = "Try plays it on the strip now. Save keeps it on the phone and the Pico, then you can pick which game moment uses it."
            textSize = 12f; setTextColor(a.getColor(R.color.text_dim)); setPadding(0, dp(12), 0, dp(4))
        })
        refresh()

        val dialog = AlertDialog.Builder(a)
            .setTitle(if (start == null) "New light pattern" else "Edit ${start.name}")
            .setView(ScrollView(a).apply { addView(col) })
            .setNegativeButton("Close", null)
            .setNeutralButton("Try on Pico", null)
            .setPositiveButton("Save & send", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener { onTry(current()) }
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener { onSave(current()); dialog.dismiss() }
        }
        dialog.show()
    }

    /** Hue / saturation / brightness sliders with a live swatch, plus quick colours. */
    private fun pickColor(i: Int) {
        val hsv = FloatArray(3).also { Color.colorToHSV(colors[i], it) }
        val swatch = View(a)
        fun paint() { swatch.background = GradientDrawable().apply { cornerRadius = dp(10).toFloat(); setColor(Color.HSVToColor(hsv)) } }
        val col = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(8), dp(20), 0) }
        col.addView(swatch, LinearLayout.LayoutParams(-1, dp(48)))
        val bars = listOf("Hue" to 360, "Saturation" to 100, "Brightness" to 100).mapIndexed { k, (title, maxV) ->
            col.addView(label(title))
            SeekBar(a).apply {
                max = maxV
                progress = if (k == 0) hsv[0].toInt() else (hsv[k] * 100).toInt()
                setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                    override fun onProgressChanged(s: SeekBar, p: Int, f: Boolean) {
                        hsv[k] = if (k == 0) p.toFloat() else p / 100f; paint()
                    }
                    override fun onStartTrackingTouch(s: SeekBar) {}
                    override fun onStopTrackingTouch(s: SeekBar) {}
                })
            }.also { col.addView(it) }
        }
        col.addView(label("Quick colours"))
        val quick = listOf(0xFFFF0000, 0xFFFF6A00, 0xFFFFAA00, 0xFFFFFF00, 0xFF00FF28, 0xFF00FFC8,
            0xFF0040FF, 0xFFA000FF, 0xFFFF00A0, 0xFFFFFFFF).map { it.toInt() }
        val row = LinearLayout(a).apply { gravity = Gravity.CENTER_VERTICAL }
        quick.forEachIndexed { q, c ->
            row.addView(View(a).apply {
                background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(c) }
                setOnClickListener {
                    Color.colorToHSV(c, hsv)
                    bars[0].progress = hsv[0].toInt(); bars[1].progress = (hsv[1] * 100).toInt(); bars[2].progress = (hsv[2] * 100).toInt()
                    paint()
                }
            }, LinearLayout.LayoutParams(0, dp(26), 1f).apply { if (q > 0) marginStart = dp(4) })
        }
        col.addView(row)
        paint()
        AlertDialog.Builder(a).setTitle("Colour ${i + 1}").setView(col)
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Use") { _, _ -> colors[i] = Color.HSVToColor(hsv); refresh() }
            .show()
    }
}
