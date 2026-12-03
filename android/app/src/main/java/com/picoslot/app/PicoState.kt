package com.picoslot.app

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/** One pin the firmware knows about: protocol key (S1, LED...), label, and whether it may be left unused. */
data class PinRole(val key: String, val label: String, val required: Boolean = false, val servo: Boolean = false,
                   val pwm: Boolean = servo)

object Pins {
    /** Same order as PINS= in the Pico's STATE line. */
    val ROLES = listOf(
        PinRole("S1", "Reel 1 servo", required = true, servo = true),
        PinRole("S2", "Reel 2 servo", required = true, servo = true),
        PinRole("S3", "Reel 3 servo", required = true, servo = true),
        PinRole("LED", "LED strip data", required = true),
        PinRole("B1", "STOP 1 button"),
        PinRole("B2", "STOP 2 button"),
        PinRole("B3", "STOP 3 button"),
        PinRole("BS", "Spin lever / button"),
        PinRole("BET", "BET button"),
        PinRole("MAXBET", "MAX BET button"),
        PinRole("CASH", "CASH OUT button"),
        PinRole("RST", "RESET / door key"),
        PinRole("MOTOR", "Hopper motor output"),
        PinRole("AUD", "Sound out (to the amp)", pwm = true),
        PinRole("VOLUP", "VOLUME + button"),
        PinRole("VOLDN", "VOLUME − button"),
        PinRole("KNOB", "Volume knob (GP26-GP28 only)"),
    )
    /** Pins added after the first firmware: left out of commands for a Pico that doesn't report them. */
    val LATER = setOf("AUD", "VOLUP", "VOLDN", "KNOB")
    val RESERVED = setOf(23, 24, 25)
    /** Every GPIO a pin can be put on (GP0-GP29 without the reserved ones). */
    val USABLE = (0..29).filter { it !in RESERVED }

    fun slice(gp: Int) = (gp shr 1) and 7

    /** Pairs of servos (or a servo and the sound pin) that share an RP2040 PWM slice, e.g. "S1 + S2 share PWM slice 0". */
    fun sliceWarnings(pins: Map<String, Int?>): List<String> {
        val servos = ROLES.filter { it.pwm }.mapNotNull { r -> pins[r.key]?.let { r.key to it } }
        val out = mutableListOf<String>()
        for (i in servos.indices) for (j in i + 1 until servos.size) {
            if (slice(servos[i].second) == slice(servos[j].second))
                out += "${servos[i].first} + ${servos[j].first} share PWM slice ${slice(servos[i].second)}"
        }
        return out
    }

    /** Only sends the newer pins (AUD, VOLUP...) the Pico reported, so older firmware isn't sent keys it
     *  doesn't know. [withAudio] = false for firmware before 2.1.0. */
    fun command(pins: Map<String, Int?>, withAudio: Boolean = true) =
        "CFG:PINS:" + ROLES.filter { it.key !in LATER || (pins.containsKey(it.key) && (it.key != "AUD" || withAudio)) }
            .joinToString(",") { "${it.key}=${pins[it.key] ?: -1}" }
}

/** What the Pico reported in its last STATE line. */
data class PicoState(
    val mode: String,                 // STANDALONE or DIAG
    val leds: Int,
    val brightness: Int,              // 0-255 cap
    val preset: String,
    val pins: Map<String, Int?>,
    val trims: List<IntArray>,        // per reel: min, max, stop (us)
    val uptimeSec: Long,
    val dirty: Boolean,
    val continuous: Boolean,
    val soundOn: Boolean? = null,     // null: firmware before 2.1.0 (no cabinet sound)
    val volume: Int = 5,              // 0-10
    val audio: String? = null,        // OK, OFF, NOPIN (no sound pin), NOFILES (sound.py missing)
    val attractSound: Boolean? = null, // idle jingle every 2 min; null: firmware before 2.1.4
    val stopMode: String? = null,     // SKILL (STOP buttons) or AUTO (reels stop by themselves); null: firmware before 2.4.0
    val spinMs: Int? = null,          // AUTO mode base spin time
) {
    companion object {
        /** "STATE:MODE=DIAG,LEDS=200,...,PINS=0,2,4,...,TRIMS=1050,1950,1500,...": values without "=" belong to the key before. */
        fun parse(line: String): PicoState? = runCatching {
            val fields = linkedMapOf<String, MutableList<String>>()
            var key = ""
            line.removePrefix("STATE:").split(",").forEach { tok ->
                val eq = tok.indexOf('=')
                if (eq > 0) { key = tok.substring(0, eq); fields[key] = mutableListOf(tok.substring(eq + 1)) }
                else fields[key]?.add(tok)
            }
            fun one(k: String) = fields[k]?.firstOrNull() ?: error("missing $k")
            val pinVals = fields["PINS"].orEmpty().map { it.trim().toInt() }
            val trimVals = fields["TRIMS"].orEmpty().map { it.trim().toInt() }
            PicoState(
                mode = one("MODE"),
                leds = one("LEDS").toInt(),
                brightness = one("BRI").toInt(),
                preset = one("PRESET"),
                // Only the roles this firmware reports (older firmware sends fewer pins).
                pins = Pins.ROLES.take(pinVals.size).mapIndexed { i, r -> r.key to pinVals[i].takeIf { it >= 0 } }.toMap(),
                trims = (0 until 3).map { r -> IntArray(3) { trimVals[r * 3 + it] } },
                uptimeSec = one("UPTIME").toLong(),
                dirty = fields["DIRTY"]?.firstOrNull() == "1",
                continuous = fields["SERVO"]?.firstOrNull() != "POS",
                soundOn = fields["SND"]?.firstOrNull()?.let { it == "1" },
                volume = fields["VOL"]?.firstOrNull()?.toIntOrNull() ?: 2,
                audio = fields["AUDIO"]?.firstOrNull(),
                attractSound = fields["ATR"]?.firstOrNull()?.let { it == "1" },
                stopMode = fields["STOP"]?.firstOrNull(),
                spinMs = fields["SPINMS"]?.firstOrNull()?.toIntOrNull(),
            )
        }.getOrNull()
    }
}

/** A named set of cabinet settings kept on the phone ("Main Cabinet 200-LED", "Bench Test"). */
data class Profile(
    val name: String, val leds: Int, val brightness: Int, val preset: String,
    val pins: Map<String, Int?>, val trims: List<IntArray>,
) {
    fun toJson(): JSONObject = JSONObject()
        .put("name", name).put("leds", leds).put("brightness", brightness).put("preset", preset)
        .put("pins", JSONObject().apply { pins.forEach { (k, v) -> put(k, v ?: -1) } })
        .put("trims", JSONArray().apply { trims.forEach { t -> put(JSONArray().apply { t.forEach { put(it) } }) } })

    /** Commands that put these settings on the Pico live (Save to Pico Flash keeps them). */
    fun commands(withAudio: Boolean = true): List<String> = listOf(
        "CFG:LEDS:$leds", "LED:BRI:$brightness", "LED:PRESET:$preset", Pins.command(pins, withAudio),
    ) + trims.mapIndexed { i, t -> "CFG:TRIM:${i + 1}:${t[0]},${t[1]},${t[2]}" }

    companion object {
        private const val PREFS = "profiles"

        fun from(name: String, s: PicoState) =
            Profile(name, s.leds, s.brightness, s.preset, s.pins, s.trims.map { it.copyOf() })

        fun fromJson(o: JSONObject): Profile? = runCatching {
            val p = o.getJSONObject("pins")
            val t = o.getJSONArray("trims")
            Profile(
                o.getString("name"), o.getInt("leds"), o.getInt("brightness"), o.getString("preset"),
                // A profile saved before a pin existed (sound, volume) leaves that pin on the Pico alone.
                Pins.ROLES.filter { p.has(it.key) || it.key !in Pins.LATER }
                    .associate { r -> r.key to p.optInt(r.key, -1).takeIf { it >= 0 } },
                (0 until 3).map { i -> t.getJSONArray(i).let { a -> IntArray(3) { a.getInt(it) } } },
            )
        }.getOrNull()

        fun load(ctx: Context): List<Profile> {
            val raw = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("list", "[]") ?: "[]"
            val arr = runCatching { JSONArray(raw) }.getOrDefault(JSONArray())
            return (0 until arr.length()).mapNotNull { fromJson(arr.getJSONObject(it)) }
        }

        fun save(ctx: Context, list: List<Profile>) {
            val arr = JSONArray().apply { list.forEach { put(it.toJson()) } }
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString("list", arr.toString()).apply()
        }
    }
}
