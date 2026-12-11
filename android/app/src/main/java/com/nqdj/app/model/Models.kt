package com.nqdj.app.model

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.log10
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin

enum class DeckId { A, B }

enum class StemMode { AUTO, FULL, DRUMS, BASS, VOX, INST }

enum class MixStyle(val apiName: String, val label: String) {
    AUTO("auto", "AUTO"),
    SMART_TRANSITION("smart_transition", "SMART TRANS"),
    SMART_FADE("smart_fade", "SMART FADE"),
    FADE_OUT("fade_out", "FADE OUT"),
    LONG_BLEND("long_blend", "BLEND"),
    FILTER_FADE("filter_fade", "FILTER"),
    QUICK_CUT("quick_cut", "CUT"),
    ECHO_OUT("echo_out", "ECHO"),
    WASH_OUT("wash_out", "WASH"),
    LOOP_ROLL("loop_roll", "ROLL"),
    BRAKE("brake", "BRAKE");

    companion object {
        fun fromApi(value: String?): MixStyle {
            val norm = value?.trim()?.lowercase() ?: return AUTO
            return entries.firstOrNull { it.apiName == norm || it.name.lowercase() == norm } ?: AUTO
        }
    }
}

enum class Vibe(val apiName: String, val label: String) {
    AUTO("auto", "AUTO"),
    WARM_UP("warm-up", "WARM UP"),
    BUILD("build", "BUILD"),
    PEAK("peak", "PEAK"),
    COOL_DOWN("cool-down", "COOL DOWN");

    companion object {
        fun fromApi(value: String?): Vibe {
            val norm = value?.trim()?.lowercase() ?: return AUTO
            return entries.firstOrNull { it.apiName == norm || it.name.lowercase() == norm } ?: AUTO
        }
    }
}

data class Track(
    val id: Long,
    val title: String,
    val artist: String,
    val genre: String,
    val bpm: Float,
    val camelot: String,
    val energy: Float,
    val durationSec: Float,
    val introEndSec: Float,
    val outroStartSec: Float,
    val loudnessDb: Float? = null,
    val hotCues: List<Float?> = listOf(null, null, null, null),
    val uri: String? = null,
    val source: String? = "local",
    val peaks: List<Float> = emptyList(),
)

data class EqState(
    val high: Float = 0f,
    val mid: Float = 0f,
    val low: Float = 0f,
)

data class FxState(
    val echo: Boolean = false,
    val freeze: Boolean = false,
    val wash: Boolean = false,
    val sweep: Boolean = false,
    val roll: Boolean = false,
    val rollBeats: Float? = null,
)

data class DeckState(
    val id: DeckId,
    val track: Track? = null,
    val loading: Boolean = false,
    val playing: Boolean = false,
    val positionSec: Float = 0f,
    val durationSec: Float = 0f,
    val rate: Float = 1f,
    val autoPitch: Boolean = true,
    val eq: EqState = EqState(),
    val filter: Float = 0f,
    val gain: Float = 1f,
    val volume: Float = 1f,
    val cueSec: Float = 0f,
    val loopBars: Int? = null,
    val slip: Boolean = false,
    val hotCues: List<Float?> = listOf(null, null, null, null),
    val stem: StemMode = StemMode.AUTO,
    val fx: FxState = FxState(),
    val peaks: List<Float> = emptyList(),
)

data class OrderQueueItem(
    val trackId: Long,
    val pos: Int,
    val energy: Float,
    val played: Boolean = false,
)

data class AiDecision(
    val id: Long,
    val kind: String,
    val answer: String,
    val reason: String,
    val ts: String,
)

data class ServerHealth(
    val ok: Boolean,
    val jevOnline: Boolean = false,
    val tracks: Int = 0,
    val phase: String = "warm-up",
    val vibe: Vibe = Vibe.AUTO,
    val mixStyle: MixStyle = MixStyle.AUTO,
    val musicDir: String = "",
)

data class NextPick(
    val trackId: Long,
    val source: String,
    val confidence: Float? = null,
    val reason: String = "",
    val phase: String = "warm-up",
)

data class VuLevels(
    val left: Float = 0f,
    val right: Float = 0f,
    val deckA: Float = 0f,
    val deckB: Float = 0f,
    val peak: Float = 0f,
    val clip: Boolean = false,
)

data class SmartCrateSummary(
    val id: String,
    val label: String,
    val count: Int,
)

enum class AvatarMood { SLEEP, IDLE, THINKING, MIXING, TALKING, LISTENING }

data class AvatarState(
    val mood: AvatarMood = AvatarMood.IDLE,
    val line: String? = null,
    val onAir: Boolean = false,
    val listenerName: String = "NQ",
    val commandReply: String? = null,
)

data class StreamResult(
    val id: String,
    val title: String,
    val artist: String,
    val durationSec: Float = 0f,
    val url: String? = null,
    val platform: String = "youtube",
    val artworkUrl: String? = null,
)

data class DjCommandResult(
    val ok: Boolean,
    val reply: String,
    val action: String? = null,
    val voiceAudioUrl: String? = null,
    val trackId: Long? = null,
)

/** Pure DJ domain math: auto-gain (-14 dBFS), equal-power crossfader, Camelot wheel, smart crates. */
object DjMath {
    const val TARGET_LOUDNESS_DB = -14.0f
    const val MIN_AUTO_GAIN = 0.45f
    const val MAX_AUTO_GAIN = 1.35f
    const val MIN_RATE = 0.84f
    const val MAX_RATE = 1.16f

    private val MIN_GAIN_DB = (20.0 * log10(MIN_AUTO_GAIN.toDouble())).toFloat()
    private val MAX_GAIN_DB = (20.0 * log10(MAX_AUTO_GAIN.toDouble())).toFloat()

    /** Computes linear trim gain targeting -14.0 dBFS, clamped to [0.45, 1.35]. */
    fun computeAutoGain(loudnessDb: Float?): Float {
        if (loudnessDb == null || !loudnessDb.isFinite()) return 1.0f
        val linear = 10.0.pow(((TARGET_LOUDNESS_DB - loudnessDb) / 20.0)).toFloat()
        return linear.coerceIn(MIN_AUTO_GAIN, MAX_AUTO_GAIN)
    }

    /** Computes dB trim targeting -14.0 dBFS, clamped to the linear gain bounds. */
    fun computeAutoGainDb(loudnessDb: Float?): Float {
        if (loudnessDb == null || !loudnessDb.isFinite()) return 0f
        return (TARGET_LOUDNESS_DB - loudnessDb).coerceIn(MIN_GAIN_DB, MAX_GAIN_DB)
    }

    /** Equal-power crossfader curve (cos / sin) for x in [0, 1]. */
    fun computeCrossfaderGains(crossfader: Float): Pair<Float, Float> {
        val x = crossfader.coerceIn(0f, 1f).toDouble()
        val angle = x * (PI / 2.0)
        return cos(angle).toFloat() to sin(angle).toFloat()
    }

    /** Parses a Camelot key like "8A" or "12B" into (number 1..12, letter 'A'|'B'). */
    fun parseCamelot(code: String?): Pair<Int, Char>? {
        val clean = code?.trim()?.uppercase() ?: return null
        if (clean.length < 2) return null
        val letter = clean.last()
        if (letter != 'A' && letter != 'B') return null
        val num = clean.dropLast(1).toIntOrNull() ?: return null
        if (num !in 1..12) return null
        return num to letter
    }

    /** Steps on the Camelot wheel: 0 same key, 1 adjacent or relative major/minor, 6 fallback if invalid. */
    fun camelotDistance(a: String?, b: String?): Int {
        val pa = parseCamelot(a) ?: return 6
        val pb = parseCamelot(b) ?: return 6
        val rawDiff = abs(pa.first - pb.first)
        val ringDiff = min(rawDiff, 12 - rawDiff)
        return ringDiff + if (pa.second == pb.second) 0 else 1
    }

    fun isCamelotCompatible(a: String?, b: String?, maxDistance: Int = 1): Boolean {
        return camelotDistance(a, b) <= maxDistance
    }

    /** Minimum relative BPM mismatch across [0.5x, 1x, 2x] tempo multipliers. */
    fun bpmDeltaRatio(bpmA: Float, bpmB: Float): Float {
        if (bpmA <= 0f || bpmB <= 0f || !bpmA.isFinite() || !bpmB.isFinite()) return 1f
        var best = Float.MAX_VALUE
        for (mult in floatArrayOf(0.5f, 1f, 2f)) {
            val delta = abs(bpmA / (bpmB * mult) - 1f)
            if (delta < best) best = delta
        }
        return best
    }

    /** Checks harmonic + tempo compatibility against a reference deck. */
    fun isHarmonicMatch(
        track: Track,
        refCamelot: String?,
        refBpm: Float?,
        maxTempoDiff: Float = 0.08f,
    ): Boolean {
        if (refCamelot.isNullOrBlank() || refBpm == null || refBpm <= 0f || track.bpm <= 0f) {
            return false
        }
        return camelotDistance(refCamelot, track.camelot) <= 1 &&
            bpmDeltaRatio(track.bpm, refBpm) <= maxTempoDiff
    }

    /** Smart pitch ratio aligning ownBpm to targetBpm across [0.5, 1, 2], falling back to [0.75, 1.3333]. */
    fun smartPitchRatio(targetBpm: Float, ownBpm: Float): Float {
        if (targetBpm <= 0f || ownBpm <= 0f || !targetBpm.isFinite() || !ownBpm.isFinite()) return 1f
        var best = Float.MAX_VALUE
        for (m in floatArrayOf(0.5f, 1f, 2f)) {
            val r = targetBpm / (ownBpm * m)
            if (abs(r - 1f) < abs(best - 1f)) best = r
        }
        if (abs(best - 1f) > 0.16f) {
            for (m in floatArrayOf(0.75f, 1.3333334f)) {
                val r = targetBpm / (ownBpm * m)
                if (abs(r - 1f) < abs(best - 1f)) best = r
            }
        }
        return best.coerceIn(MIN_RATE, MAX_RATE)
    }

    /**
     * Analyzes waveform peaks + real duration + BPM to determine beat-bar-aligned
     * `(introEndSec, outroStartSec)` mix points when backend metadata isn't present.
     */
    fun analyzeMixPoints(
        peaks: List<Float>,
        durationSec: Float,
        bpm: Float,
    ): Pair<Float, Float> {
        val safeDur = durationSec.coerceAtLeast(1f)
        val safeBpm = if (bpm > 40f && bpm.isFinite()) bpm else 120f
        val barSec = (4f * 60f / safeBpm).coerceIn(1.2f, 4.0f)

        val defaultIntro = min(32f, safeDur * 0.16f)
        val defaultHeadroom = (safeDur * 0.18f).coerceIn(14f, 34f)
        val defaultOutro = (safeDur - defaultHeadroom).coerceAtLeast(safeDur * 0.58f)

        if (peaks.size < 16 || safeDur < 25f) {
            return defaultIntro.coerceIn(2f, safeDur * 0.35f) to
                defaultOutro.coerceIn(safeDur * 0.5f, (safeDur - 8f).coerceAtLeast(safeDur * 0.5f))
        }

        val sorted = peaks.sorted()
        val median = sorted[sorted.size / 2].coerceAtLeast(0.05f)

        // Intro: find first bucket in [3%..32%] reaching >= 65% of median track energy
        val introStartIdx = (peaks.size * 0.03f).toInt().coerceAtLeast(1)
        val introEndIdx = (peaks.size * 0.32f).toInt().coerceAtLeast(introStartIdx + 1)
        var foundIntroSec = defaultIntro
        for (i in introStartIdx until introEndIdx) {
            if (peaks[i] >= median * 0.65f) {
                foundIntroSec = (i.toFloat() / peaks.size) * safeDur
                break
            }
        }
        val introBars = kotlin.math.round(foundIntroSec / barSec).toInt().coerceAtLeast(1)
        val snappedIntro = (introBars * barSec).coerceIn(4f, safeDur * 0.35f)

        // Outro: scan [62%..91%] for sustained drop below 75% of median energy
        val outroStartIdx = (peaks.size * 0.62f).toInt().coerceAtLeast(introEndIdx)
        val outroEndIdx = (peaks.size * 0.91f).toInt().coerceAtLeast(outroStartIdx + 1)
        var foundOutroSec = defaultOutro
        for (i in outroStartIdx until outroEndIdx) {
            val windowEnd = min(peaks.size, i + 4)
            val avg = peaks.subList(i, windowEnd).average().toFloat()
            if (avg <= median * 0.72f) {
                foundOutroSec = (i.toFloat() / peaks.size) * safeDur
                break
            }
        }
        val minOutro = safeDur * 0.55f
        val maxOutro = (safeDur - 14f).coerceAtLeast(minOutro)
        val clampedOutro = foundOutroSec.coerceIn(minOutro, maxOutro)
        val outroBars = kotlin.math.round(clampedOutro / barSec).toInt().coerceAtLeast(1)
        val snappedOutro = (outroBars * barSec).coerceIn(minOutro, maxOutro)

        return snappedIntro to snappedOutro
    }

    /**
     * Picks the best transition style dynamically for the track pair (matching Desktop rules.py)
     * whenever AUTO or SMART_TRANSITION is active.
     */
    fun pickSmartMixStyle(
        outTrack: Track?,
        inTrack: Track?,
        requestedStyle: MixStyle,
    ): MixStyle {
        if (requestedStyle != MixStyle.AUTO && requestedStyle != MixStyle.SMART_TRANSITION) {
            return requestedStyle
        }
        if (outTrack == null || inTrack == null) return MixStyle.SMART_FADE

        val bpmDelta = bpmDeltaRatio(outTrack.bpm, inTrack.bpm)
        val keyDist = camelotDistance(outTrack.camelot, inTrack.camelot)
        val energyJump = inTrack.energy - outTrack.energy

        return when {
            bpmDelta > 0.14f && energyJump >= 0.18f -> MixStyle.BRAKE
            bpmDelta > 0.14f && energyJump <= -0.10f -> MixStyle.ECHO_OUT
            bpmDelta > 0.14f -> MixStyle.FILTER_FADE
            bpmDelta > 0.08f -> MixStyle.FILTER_FADE
            keyDist <= 1 && outTrack.energy >= 0.65f && inTrack.energy >= 0.65f -> MixStyle.LONG_BLEND
            else -> MixStyle.SMART_FADE
        }
    }

    /** Builds Smart Crate pills matching NQ DJ's library filters. */
    fun computeSmartCrates(
        tracks: List<Track>,
        refCamelot: String?,
        refBpm: Float?,
    ): List<SmartCrateSummary> {
        val crates = mutableListOf(
            SmartCrateSummary("ALL", "ALL CRATE", tracks.size),
        )
        if (!refCamelot.isNullOrBlank() && refBpm != null && refBpm > 0f) {
            val harmCount = tracks.count { isHarmonicMatch(it, refCamelot, refBpm) }
            crates += SmartCrateSummary("HARMONIC", "HARMONIC", harmCount)
        }
        val warm = tracks.count { it.energy < 0.45f }
        val groove = tracks.count { it.energy >= 0.45f && it.energy < 0.72f }
        val peak = tracks.count { it.energy >= 0.72f }
        if (warm > 0) crates += SmartCrateSummary("WARMUP", "WARMUP", warm)
        if (groove > 0) crates += SmartCrateSummary("GROOVE", "GROOVE", groove)
        if (peak > 0) crates += SmartCrateSummary("PEAK", "PEAK", peak)

        val genreCounts = linkedMapOf<String, Int>()
        for (t in tracks) {
            val g = t.genre.trim()
            if (g.isNotEmpty()) {
                genreCounts[g] = (genreCounts[g] ?: 0) + 1
            }
        }
        genreCounts.entries
            .sortedWith(compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key.lowercase() })
            .take(4)
            .forEach { (g, cnt) ->
                crates += SmartCrateSummary("GENRE:$g", g.uppercase(), cnt)
            }
        return crates
    }

    /** Filters tracks by Smart Crate ID ("ALL", "HARMONIC", "WARMUP", "GROOVE", "PEAK", "GENRE:<name>", or genre). */
    fun filterByCrate(
        tracks: List<Track>,
        crateId: String,
        refCamelot: String? = null,
        refBpm: Float? = null,
    ): List<Track> {
        val key = crateId.trim()
        return when {
            key.isEmpty() || key.equals("ALL", ignoreCase = true) -> tracks
            key.equals("HARMONIC", ignoreCase = true) -> {
                if (refCamelot.isNullOrBlank() || refBpm == null || refBpm <= 0f) tracks
                else tracks.filter { isHarmonicMatch(it, refCamelot, refBpm) }
            }
            key.equals("WARMUP", ignoreCase = true) -> tracks.filter { it.energy < 0.45f }
            key.equals("GROOVE", ignoreCase = true) -> tracks.filter { it.energy >= 0.45f && it.energy < 0.72f }
            key.equals("PEAK", ignoreCase = true) -> tracks.filter { it.energy >= 0.72f }
            key.startsWith("GENRE:", ignoreCase = true) -> {
                val targetGenre = key.substring(6).trim()
                tracks.filter { it.genre.trim().equals(targetGenre, ignoreCase = true) }
            }
            else -> tracks.filter { it.genre.trim().equals(key, ignoreCase = true) }
        }
    }
}
