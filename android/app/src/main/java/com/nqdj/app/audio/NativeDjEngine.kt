package com.nqdj.app.audio

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.media.PlaybackParams
import android.media.audiofx.Equalizer
import android.media.audiofx.PresetReverb
import android.net.Uri
import android.speech.tts.TextToSpeech
import com.nqdj.app.data.NqDjRepository
import java.io.File
import java.io.FileOutputStream
import java.util.Locale
import kotlin.math.log10
import kotlin.math.sqrt
import com.nqdj.app.model.DeckId
import com.nqdj.app.model.DeckState
import com.nqdj.app.model.DjMath
import com.nqdj.app.model.EqState
import com.nqdj.app.model.FxState
import com.nqdj.app.model.MixStyle
import com.nqdj.app.model.StemMode
import com.nqdj.app.model.Track
import com.nqdj.app.model.Vibe
import com.nqdj.app.model.VuLevels
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin

/**
 * Native dual-deck Android DJ audio engine built on MediaPlayer + PlaybackParams + Equalizer AudioEffect.
 * Supports real-time tempo sync, 3-band EQ, 6-mode stem profiles, LP/HP filter curve,
 * -14 dBFS auto-gain, equal-power crossfader, hot cues, beat-quantized loops/slip/roll,
 * performance FX (Echo, Freeze, Wash, Sweep, Roll, Brake), VU metering, and AutoDJ transitions.
 */
class NativeDjEngine(
    private val context: Context? = null,
    private val repository: NqDjRepository? = null,
    private val dispatcher: CoroutineDispatcher = Dispatchers.Default,
) {
    private val scope = CoroutineScope(SupervisorJob() + dispatcher)

    private val _deckAState = MutableStateFlow(DeckState(id = DeckId.A))
    val deckAState: StateFlow<DeckState> = _deckAState.asStateFlow()

    private val _deckBState = MutableStateFlow(DeckState(id = DeckId.B))
    val deckBState: StateFlow<DeckState> = _deckBState.asStateFlow()

    private val _crossfader = MutableStateFlow(0.5f)
    val crossfader: StateFlow<Float> = _crossfader.asStateFlow()

    private val _masterVolume = MutableStateFlow(0.9f)
    val masterVolume: StateFlow<Float> = _masterVolume.asStateFlow()

    private val _vuLevel = MutableStateFlow(0f)
    val vuLevel: StateFlow<Float> = _vuLevel.asStateFlow()

    private val _vuLevels = MutableStateFlow(VuLevels())
    val vuLevels: StateFlow<VuLevels> = _vuLevels.asStateFlow()

    private val _masterBpm = MutableStateFlow(120f)
    val masterBpm: StateFlow<Float> = _masterBpm.asStateFlow()

    private val _autoDjEnabled = MutableStateFlow(false)
    val autoDjEnabled: StateFlow<Boolean> = _autoDjEnabled.asStateFlow()

    private val _vibe = MutableStateFlow(Vibe.AUTO)
    val vibe: StateFlow<Vibe> = _vibe.asStateFlow()

    private val _mixStyle = MutableStateFlow(MixStyle.AUTO)
    val mixStyle: StateFlow<MixStyle> = _mixStyle.asStateFlow()

    private val _autoTransitionProgress = MutableStateFlow<Float?>(null)
    val autoTransitionProgress: StateFlow<Float?> = _autoTransitionProgress.asStateFlow()

    private val _liveDeckId = MutableStateFlow<DeckId?>(null)
    val liveDeckId: StateFlow<DeckId?> = _liveDeckId.asStateFlow()

    /** Optional hook invoked by AutoDJ when the active deck reaches its mix-out phrase and the other deck needs a track. */
    var onAutoMixNeeded: ((fromDeck: DeckId, toDeck: DeckId) -> Unit)? = null

    /** Optional hook invoked when a deck finishes playing naturally. */
    var onDeckEnded: ((deckId: DeckId) -> Unit)? = null

    /** Optional hook invoked when an automated or manual transition begins. */
    var onTransitionStarted: ((fromDeck: DeckId, toDeck: DeckId, outTrack: Track?, inTrack: Track) -> Unit)? = null

    /** Optional hook invoked when a transition completes so ViewModel can preload the next track onto the cleared deck. */
    var onTransitionCompleted: ((clearedDeck: DeckId, liveDeck: DeckId) -> Unit)? = null

    private inner class DeckSlot(val id: DeckId) {
        var player: MediaPlayer? = null
        var equalizer: Equalizer? = null
        var reverb: PresetReverb? = null
        var prepared: Boolean = false
        var preloadedAsNext: Boolean = false
        var loadToken: Long = 0L

        var loopStartSec: Float? = null
        var loopEndSec: Float? = null
        var slipAnchorAtMs: Long = 0L
        var slipAnchorPosSec: Float = 0f
        var rollAnchorPosSec: Float? = null

        var autoDuckGain: Float = 1f
        var fxGainMod: Float = 1f
        var autoStemEffective: StemMode = StemMode.FULL
        var lastSimTickMs: Long = 0L

        var sweepJob: Job? = null
        var fxLoopJob: Job? = null
        var brakeJob: Job? = null
        var easeTempoJob: Job? = null
    }

    private val slotA = DeckSlot(DeckId.A)
    private val slotB = DeckSlot(DeckId.B)

    private var transitionJob: Job? = null
    private var voiceJob: Job? = null
    private var voicePlayer: MediaPlayer? = null
    private var sfxPlayer: MediaPlayer? = null
    private var ttsEngine: TextToSpeech? = null
    @Volatile
    private var ttsReady = false
    private var voiceToken: Long = 0L
    @Volatile
    private var voiceDuckGain: Float = 1f
    private var autoMixRequestedForPos = false
    private val tickerJob: Job

    init {
        tickerJob = scope.launch {
            while (isActive) {
                tickEngine()
                delay(25L)
            }
        }
    }

    private fun stateFlow(deckId: DeckId): MutableStateFlow<DeckState> =
        if (deckId == DeckId.A) _deckAState else _deckBState

    private fun slot(deckId: DeckId): DeckSlot =
        if (deckId == DeckId.A) slotA else slotB

    private fun otherDeck(deckId: DeckId): DeckId =
        if (deckId == DeckId.A) DeckId.B else DeckId.A

    suspend fun loadTrack(deckId: DeckId, track: Track, asNextPreload: Boolean = false) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        val token = ++s.loadToken

        s.easeTempoJob?.cancel()
        s.preloadedAsNext = false
        stopDeckInternal(deckId, resetTrack = false)
        val autoGain = computeAutoGain(track.loudnessDb)
        val initialCues = if (track.hotCues.size == 4) track.hotCues else listOf(0f, track.introEndSec, null, track.outroStartSec)

        flow.update {
            it.copy(
                track = track,
                loading = true,
                playing = false,
                positionSec = 0f,
                durationSec = track.durationSec,
                rate = 1f,
                gain = autoGain,
                cueSec = 0f,
                loopBars = null,
                hotCues = initialCues,
                fx = FxState(),
                peaks = track.peaks,
            )
        }

        val resolvedUri = track.uri ?: repository?.audioUrl(track.id)
        var playableUri = resolvedUri
        if (!resolvedUri.isNullOrBlank() &&
            (resolvedUri.startsWith("http://", true) || resolvedUri.startsWith("https://", true)) &&
            context != null &&
            repository != null
        ) {
            val cacheFile = java.io.File(context.cacheDir, "nq_track_${track.id}.bin")
            val cached = repository.downloadToCache(resolvedUri, cacheFile)
            if (cached != null) playableUri = cached.absolutePath
        }

        var preparedPlayer: MediaPlayer? = null
        var realDurationSec = track.durationSec

        if (!playableUri.isNullOrBlank()) {
            preparedPlayer = withContext(Dispatchers.IO) {
                prepareMediaPlayer(playableUri)
            }
            if (preparedPlayer == null && playableUri != resolvedUri && !resolvedUri.isNullOrBlank()) {
                preparedPlayer = withContext(Dispatchers.IO) {
                    prepareMediaPlayer(resolvedUri)
                }
            }
        }

        if (token != s.loadToken) {
            safeReleasePlayer(preparedPlayer)
            return
        }

        if (preparedPlayer != null) {
            s.player = preparedPlayer
            s.prepared = true
            val durMs = runCatching { preparedPlayer.duration }.getOrDefault(0)
            if (durMs > 0) realDurationSec = durMs / 1000f

            attachAudioEffects(s, preparedPlayer.audioSessionId)
            preparedPlayer.setOnCompletionListener {
                scope.launch {
                    handlePlaybackCompleted(deckId)
                }
            }
        } else {
            s.player = null
            s.prepared = false
        }

        val decodedPeaks = if (track.peaks.isNotEmpty()) {
            track.peaks
        } else {
            val peakSourceTrack = if (!playableUri.isNullOrBlank() && playableUri != track.uri) {
                track.copy(uri = playableUri)
            } else {
                track
            }
            repository?.decodeWaveformPeaks(peakSourceTrack, 240)
                ?: NqDjRepository.generateProceduralPeaks(track.id, realDurationSec, track.energy, 240)
        }

        if (token != s.loadToken) return

        val finalGain = if (track.loudnessDb == null && decodedPeaks.isNotEmpty()) {
            val sorted = decodedPeaks.sorted()
            val p75 = sorted[((sorted.size - 1) * 0.75f).toInt().coerceIn(0, sorted.size - 1)]
            val estRms = (p75 * 0.55f).coerceAtLeast(1e-4f)
            val estDb = 20f * log10(estRms)
            computeAutoGain(estDb)
        } else {
            autoGain
        }

        val (effectiveIntro, effectiveOutro) = if (
            track.peaks.isEmpty() ||
            abs(realDurationSec - track.durationSec) > 3f ||
            track.outroStartSec >= realDurationSec - 8f
        ) {
            DjMath.analyzeMixPoints(decodedPeaks, realDurationSec, track.bpm)
        } else {
            track.introEndSec to track.outroStartSec
        }

        val updatedTrack = track.copy(
            durationSec = realDurationSec,
            introEndSec = effectiveIntro,
            outroStartSec = effectiveOutro,
            peaks = decodedPeaks,
        )
        s.preloadedAsNext = asNextPreload
        flow.update {
            it.copy(
                track = updatedTrack,
                loading = false,
                durationSec = realDurationSec,
                gain = finalGain,
                peaks = decodedPeaks,
            )
        }

        syncAutoPitchIfNeeded()
        applyDeckAudioParams(deckId)
        updateMasterBpm()
    }

    fun markPreloadedAsNext(deckId: DeckId, ready: Boolean = true) {
        slot(deckId).preloadedAsNext = ready
    }

    fun isPreloadedAsNext(deckId: DeckId): Boolean = slot(deckId).preloadedAsNext

    private fun prepareMediaPlayer(
        uriString: String,
        contentType: Int = AudioAttributes.CONTENT_TYPE_MUSIC,
    ): MediaPlayer? {
        var mp: MediaPlayer? = null
        return try {
            mp = MediaPlayer().apply {
                setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(contentType)
                        .build()
                )
            }
            if ((uriString.startsWith("content://") || uriString.startsWith("file://")) && context != null) {
                mp.setDataSource(context, Uri.parse(uriString))
            } else {
                mp.setDataSource(uriString)
            }
            mp.prepare()
            mp
        } catch (_: Throwable) {
            safeReleasePlayer(mp)
            null
        }
    }

    /** Plays DJ Avatar voice audio alongside music, ducking decks by 25% and restoring smoothly. */
    fun playVoiceUrl(url: String) {
        val cleanUrl = url.trim()
        if (cleanUrl.isEmpty()) return

        val token = ++voiceToken
        voiceJob?.cancel()
        safeReleasePlayer(voicePlayer)
        voicePlayer = null

        voiceJob = scope.launch {
            val mp = withContext(Dispatchers.IO) {
                prepareMediaPlayer(cleanUrl, AudioAttributes.CONTENT_TYPE_SPEECH)
            }
            if (token != voiceToken || !isActive) {
                safeReleasePlayer(mp)
                return@launch
            }
            if (mp == null) {
                voiceDuckGain = 1f
                applyDeckAudioParams(DeckId.A)
                applyDeckAudioParams(DeckId.B)
                return@launch
            }

            voicePlayer = mp
            voiceDuckGain = 0.75f
            applyDeckAudioParams(DeckId.A)
            applyDeckAudioParams(DeckId.B)

            mp.setOnCompletionListener {
                scope.launch { restoreVoiceDuckingAndRelease(token, mp) }
            }
            mp.setOnErrorListener { _, _, _ ->
                scope.launch { restoreVoiceDuckingAndRelease(token, mp) }
                true
            }

            val started = runCatching {
                mp.start()
                true
            }.getOrDefault(false)
            if (!started) {
                restoreVoiceDuckingAndRelease(token, mp)
            }
        }
    }

    /** Fallback native Android TTS speech when Groq Orpheus audio is unavailable/offline. */
    fun speakTextFallback(text: String) {
        val ctx = context ?: return
        val clean = text.trim()
        if (clean.isEmpty()) return
        if (ttsEngine == null) {
            ttsEngine = TextToSpeech(ctx.applicationContext) { status ->
                if (status == TextToSpeech.SUCCESS) {
                    ttsEngine?.language = Locale.US
                    ttsReady = true
                    ttsEngine?.speak(clean, TextToSpeech.QUEUE_FLUSH, null, "nqdj_${System.currentTimeMillis()}")
                }
            }
        } else if (ttsReady) {
            ttsEngine?.speak(clean, TextToSpeech.QUEUE_FLUSH, null, "nqdj_${System.currentTimeMillis()}")
        }
    }

    /** Plays synthesized native club DJ SFX pads (HORN, SIREN, REWIND, DROP) without a server. */
    fun triggerSamplerPad(padId: String) {
        val ctx = context ?: return
        val key = padId.trim().uppercase()
        scope.launch(Dispatchers.IO) {
            val wavFile = File(ctx.cacheDir, "nq_sfx_${key.lowercase()}.wav")
            if (!wavFile.exists() || wavFile.length() < 1024L) {
                writeSynthSfxWav(key, wavFile)
            }
            val mp = prepareMediaPlayer(wavFile.absolutePath, AudioAttributes.CONTENT_TYPE_MUSIC) ?: return@launch
            safeReleasePlayer(sfxPlayer)
            sfxPlayer = mp
            mp.setVolume(_masterVolume.value * 0.9f, _masterVolume.value * 0.9f)
            mp.setOnCompletionListener { player ->
                if (sfxPlayer === player) sfxPlayer = null
                safeReleasePlayer(player)
            }
            runCatching { mp.start() }
        }
    }

    private fun writeSynthSfxWav(key: String, outFile: File) {
        val sampleRate = 22050
        val durSec = when (key) {
            "HORN" -> 0.85f
            "SIREN" -> 1.15f
            "REWIND" -> 0.70f
            else -> 1.0f // DROP
        }
        val numSamples = (sampleRate * durSec).toInt()
        val pcm = ShortArray(numSamples)
        var phase1 = 0.0
        var phase2 = 0.0
        for (i in 0 until numSamples) {
            val t = i.toFloat() / numSamples
            val env = when {
                t < 0.03f -> t / 0.03f
                t > 0.75f -> (1f - t) / 0.25f
                else -> 1f
            }.coerceIn(0f, 1f)
            val s = when (key) {
                "HORN" -> {
                    val freq1 = 440.0 * (1.0 + 0.015 * sin(t * 28.0))
                    val freq2 = 554.37 * (1.0 + 0.015 * sin(t * 28.0))
                    phase1 += 2.0 * Math.PI * freq1 / sampleRate
                    phase2 += 2.0 * Math.PI * freq2 / sampleRate
                    val saw1 = 2.0 * ((phase1 / (2.0 * Math.PI)) % 1.0) - 1.0
                    val saw2 = 2.0 * ((phase2 / (2.0 * Math.PI)) % 1.0) - 1.0
                    ((saw1 * 0.5 + saw2 * 0.5) * env * 0.55)
                }
                "SIREN" -> {
                    val lfo = 620.0 + 360.0 * sin(t * 4.0 * Math.PI)
                    phase1 += 2.0 * Math.PI * lfo / sampleRate
                    sin(phase1) * env * 0.55
                }
                "REWIND" -> {
                    val sweep = 180.0 + 1600.0 * (t * t)
                    phase1 += 2.0 * Math.PI * sweep / sampleRate
                    sin(phase1) * env * 0.65
                }
                else -> {
                    val subFreq = 135.0 * Math.pow(0.32, t.toDouble())
                    phase1 += 2.0 * Math.PI * subFreq / sampleRate
                    sin(phase1) * (1f - t * 0.8f) * 0.85
                }
            }
            pcm[i] = (s.coerceIn(-0.98, 0.98) * 32767.0).toInt().toShort()
        }
        writePcm16Wav(outFile, sampleRate, pcm)
    }

    private fun writePcm16Wav(file: File, sampleRate: Int, samples: ShortArray) {
        val dataSize = samples.size * 2
        val totalSize = 36 + dataSize
        FileOutputStream(file).use { out ->
            out.write(byteArrayOf('R'.code.toByte(), 'I'.code.toByte(), 'F'.code.toByte(), 'F'.code.toByte()))
            out.write(intLe(totalSize))
            out.write(byteArrayOf('W'.code.toByte(), 'A'.code.toByte(), 'V'.code.toByte(), 'E'.code.toByte()))
            out.write(byteArrayOf('f'.code.toByte(), 'm'.code.toByte(), 't'.code.toByte(), ' '.code.toByte()))
            out.write(intLe(16))
            out.write(shortLe(1))
            out.write(shortLe(1))
            out.write(intLe(sampleRate))
            out.write(intLe(sampleRate * 2))
            out.write(shortLe(2))
            out.write(shortLe(16))
            out.write(byteArrayOf('d'.code.toByte(), 'a'.code.toByte(), 't'.code.toByte(), 'a'.code.toByte()))
            out.write(intLe(dataSize))
            val bytes = ByteArray(dataSize)
            for (i in samples.indices) {
                val v = samples[i].toInt()
                bytes[i * 2] = (v and 0xff).toByte()
                bytes[i * 2 + 1] = ((v shr 8) and 0xff).toByte()
            }
            out.write(bytes)
        }
    }

    private fun intLe(v: Int): ByteArray = byteArrayOf(
        (v and 0xff).toByte(),
        ((v shr 8) and 0xff).toByte(),
        ((v shr 16) and 0xff).toByte(),
        ((v shr 24) and 0xff).toByte(),
    )

    private fun shortLe(v: Int): ByteArray = byteArrayOf(
        (v and 0xff).toByte(),
        ((v shr 8) and 0xff).toByte(),
    )

    private suspend fun restoreVoiceDuckingAndRelease(token: Long, mp: MediaPlayer) {
        if (voicePlayer === mp) {
            voicePlayer = null
        }
        safeReleasePlayer(mp)
        if (token != voiceToken) return

        val startDuck = voiceDuckGain
        val steps = 5
        for (i in 1..steps) {
            if (token != voiceToken) return
            voiceDuckGain = startDuck + (1f - startDuck) * (i.toFloat() / steps)
            applyDeckAudioParams(DeckId.A)
            applyDeckAudioParams(DeckId.B)
            delay(50L)
        }
        if (token == voiceToken) {
            voiceDuckGain = 1f
            applyDeckAudioParams(DeckId.A)
            applyDeckAudioParams(DeckId.B)
        }
    }

    private fun attachAudioEffects(s: DeckSlot, sessionId: Int) {
        if (sessionId <= 0) return
        try {
            s.equalizer = Equalizer(0, sessionId).apply { enabled = true }
        } catch (_: Throwable) {
            s.equalizer = null
        }
        try {
            s.reverb = PresetReverb(0, sessionId).apply {
                preset = PresetReverb.PRESET_NONE
                enabled = false
            }
        } catch (_: Throwable) {
            s.reverb = null
        }
    }

    fun play(deckId: DeckId) {
        val flow = stateFlow(deckId)
        val state = flow.value
        if (state.track == null || state.loading) return
        val s = slot(deckId)

        if (_liveDeckId.value == null) {
            _liveDeckId.value = deckId
        }
        s.lastSimTickMs = System.currentTimeMillis()

        val mp = s.player
        if (mp != null && s.prepared) {
            try {
                val targetMs = (state.positionSec * 1000f).toInt().coerceIn(0, max(0, mp.duration - 10))
                if (abs(mp.currentPosition - targetMs) > 120) {
                    mp.seekTo(targetMs)
                }
                if (!mp.isPlaying) mp.start()
                applyPlaybackRateToPlayer(mp, state.rate)
            } catch (_: Throwable) {
            }
        }

        flow.update { it.copy(playing = true) }
        syncAutoPitchIfNeeded()
        syncAutoStems()
        applyDeckAudioParams(deckId)
        updateMasterBpm()
    }

    fun pause(deckId: DeckId) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        val currentPos = readAccuratePositionSec(deckId)
        try {
            if (s.player?.isPlaying == true) {
                s.player?.pause()
            }
        } catch (_: Throwable) {
        }
        flow.update { it.copy(playing = false, positionSec = currentPos) }
        syncAutoStems()
        updateMasterBpm()
    }

    fun togglePlay(deckId: DeckId) {
        if (stateFlow(deckId).value.playing) pause(deckId) else play(deckId)
    }

    fun stop(deckId: DeckId) {
        stopDeckInternal(deckId, resetTrack = false)
    }

    private fun stopDeckInternal(deckId: DeckId, resetTrack: Boolean) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        s.sweepJob?.cancel()
        s.fxLoopJob?.cancel()
        s.brakeJob?.cancel()
        s.loopStartSec = null
        s.loopEndSec = null
        s.rollAnchorPosSec = null
        s.autoDuckGain = 1f
        s.fxGainMod = 1f

        try {
            s.player?.let { mp ->
                if (mp.isPlaying) mp.pause()
                mp.seekTo(0)
            }
        } catch (_: Throwable) {
        }

        if (resetTrack) {
            releaseSlotAudio(s)
            flow.value = DeckState(id = deckId)
        } else {
            val cuePos = flow.value.cueSec
            try {
                s.player?.seekTo((cuePos * 1000f).toInt())
            } catch (_: Throwable) {
            }
            flow.update {
                it.copy(
                    playing = false,
                    positionSec = cuePos,
                    loopBars = null,
                    fx = FxState(),
                )
            }
        }
        syncAutoStems()
        updateMasterBpm()
    }

    fun seek(deckId: DeckId, positionSec: Float) {
        val flow = stateFlow(deckId)
        val state = flow.value
        val maxDur = max(0f, state.durationSec)
        val clamped = positionSec.coerceIn(0f, maxDur)
        val s = slot(deckId)

        try {
            if (s.prepared) {
                s.player?.seekTo((clamped * 1000f).toInt())
            }
        } catch (_: Throwable) {
        }
        s.lastSimTickMs = System.currentTimeMillis()
        flow.update { it.copy(positionSec = clamped) }
    }

    fun nudge(deckId: DeckId, deltaSec: Float) {
        val cur = stateFlow(deckId).value.positionSec
        seek(deckId, cur + deltaSec)
    }

    fun cue(deckId: DeckId) {
        val flow = stateFlow(deckId)
        val state = flow.value
        if (state.playing) {
            pause(deckId)
            seek(deckId, state.cueSec)
        } else {
            val snapped = snapToDownbeat(state.track, state.positionSec)
            flow.update { it.copy(cueSec = snapped, positionSec = snapped) }
            seek(deckId, snapped)
        }
    }

    fun sync(deckId: DeckId) {
        val own = stateFlow(deckId).value
        val other = stateFlow(otherDeck(deckId)).value
        val ownTrack = own.track ?: return
        val otherTrack = other.track ?: return

        val targetBpm = otherTrack.bpm * other.rate
        val targetRate = DjMath.smartPitchRatio(targetBpm, ownTrack.bpm)
        setRate(deckId, targetRate)

        if (own.playing && other.playing && ownTrack.bpm > 0f && otherTrack.bpm > 0f) {
            val ownBeat = 60f / (ownTrack.bpm * targetRate)
            val otherBeat = 60f / targetBpm
            val otherPhase = (other.positionSec / otherBeat) % 1f
            val ownPhase = (own.positionSec / ownBeat) % 1f
            var diff = otherPhase - ownPhase
            if (diff > 0.5f) diff -= 1f
            if (diff < -0.5f) diff += 1f
            if (abs(diff) > 0.02f) {
                seek(deckId, own.positionSec + diff * ownBeat)
            }
        }
    }

    fun setRate(deckId: DeckId, rate: Float) {
        val clamped = rate.coerceIn(DjMath.MIN_RATE, DjMath.MAX_RATE)
        val flow = stateFlow(deckId)
        val s = slot(deckId)
        flow.update { it.copy(rate = clamped) }
        s.player?.let { mp ->
            if (s.prepared) {
                try {
                    if (mp.isPlaying) applyPlaybackRateToPlayer(mp, clamped)
                } catch (_: Throwable) {
                }
            }
        }
        updateMasterBpm()
    }

    fun setAutoPitch(deckId: DeckId, enabled: Boolean) {
        stateFlow(deckId).update { it.copy(autoPitch = enabled) }
        if (enabled) syncAutoPitchIfNeeded()
    }

    fun setEq(deckId: DeckId, high: Float? = null, mid: Float? = null, low: Float? = null) {
        stateFlow(deckId).update { state ->
            val nextEq = EqState(
                high = (high ?: state.eq.high).coerceIn(-1f, 1f),
                mid = (mid ?: state.eq.mid).coerceIn(-1f, 1f),
                low = (low ?: state.eq.low).coerceIn(-1f, 1f),
            )
            state.copy(eq = nextEq)
        }
        applyDeckAudioParams(deckId)
    }

    fun updateEq(deckId: DeckId, eq: EqState) {
        setEq(deckId, high = eq.high, mid = eq.mid, low = eq.low)
    }

    fun setFilter(deckId: DeckId, filter: Float) {
        stateFlow(deckId).update { it.copy(filter = filter.coerceIn(-1f, 1f)) }
        applyDeckAudioParams(deckId)
    }

    fun setGain(deckId: DeckId, gain: Float) {
        stateFlow(deckId).update { it.copy(gain = gain.coerceIn(0f, 1.5f)) }
        applyDeckAudioParams(deckId)
    }

    fun setChannelVolume(deckId: DeckId, volume: Float) {
        stateFlow(deckId).update { it.copy(volume = volume.coerceIn(0f, 1f)) }
        applyDeckAudioParams(deckId)
    }

    fun setCrossfader(value: Float) {
        _crossfader.value = value.coerceIn(0f, 1f)
        _liveDeckId.value = when {
            _crossfader.value <= 0.25f -> DeckId.A
            _crossfader.value >= 0.75f -> DeckId.B
            else -> _liveDeckId.value
        }
        applyDeckAudioParams(DeckId.A)
        applyDeckAudioParams(DeckId.B)
        updateMasterBpm()
    }

    fun setMasterVolume(value: Float) {
        _masterVolume.value = value.coerceIn(0f, 1f)
        applyDeckAudioParams(DeckId.A)
        applyDeckAudioParams(DeckId.B)
    }

    fun toggleLoop(deckId: DeckId, bars: Int) {
        val flow = stateFlow(deckId)
        val state = flow.value
        val track = state.track ?: return
        val s = slot(deckId)

        if (state.loopBars == bars) {
            clearLoop(deckId)
            return
        }

        val beatPeriod = 60f / max(40f, track.bpm)
        val barDur = 4f * beatPeriod
        val pos = state.positionSec
        val startBar = floor((pos / barDur).toDouble()).toFloat() * barDur
        val loopStart = startBar.coerceIn(0f, max(0f, state.durationSec - barDur))
        val loopEnd = (loopStart + bars * barDur).coerceAtMost(state.durationSec)

        if (state.slip && state.playing && s.loopStartSec == null) {
            s.slipAnchorAtMs = System.currentTimeMillis()
            s.slipAnchorPosSec = pos
        }
        s.loopStartSec = loopStart
        s.loopEndSec = loopEnd
        flow.update { it.copy(loopBars = bars) }
    }

    fun clearLoop(deckId: DeckId) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        val state = flow.value
        val wasSlipLooping = state.slip && state.playing && s.loopStartSec != null

        s.loopStartSec = null
        s.loopEndSec = null
        flow.update { it.copy(loopBars = null) }

        if (wasSlipLooping && s.slipAnchorAtMs > 0L) {
            val elapsedSec = (System.currentTimeMillis() - s.slipAnchorAtMs) / 1000f
            val slipTarget = (s.slipAnchorPosSec + elapsedSec * state.rate)
                .coerceIn(0f, max(0f, state.durationSec - 0.1f))
            s.slipAnchorAtMs = 0L
            seek(deckId, slipTarget)
        }
    }

    fun toggleSlip(deckId: DeckId) {
        val flow = stateFlow(deckId)
        val next = !flow.value.slip
        flow.update { it.copy(slip = next) }
        if (!next) {
            val s = slot(deckId)
            if (s.loopStartSec != null && s.slipAnchorAtMs > 0L && flow.value.playing) {
                val elapsedSec = (System.currentTimeMillis() - s.slipAnchorAtMs) / 1000f
                val target = s.slipAnchorPosSec + elapsedSec * flow.value.rate
                s.slipAnchorAtMs = 0L
                s.loopStartSec = null
                s.loopEndSec = null
                flow.update { it.copy(loopBars = null) }
                seek(deckId, target)
            }
        }
    }

    fun triggerHotCue(deckId: DeckId, index: Int, setMode: Boolean = false) {
        if (index !in 0..3) return
        val flow = stateFlow(deckId)
        val state = flow.value
        val track = state.track ?: return
        val existing = state.hotCues.getOrNull(index)

        if (setMode || existing == null) {
            val snapped = snapToDownbeat(track, state.positionSec)
            val updated = state.hotCues.toMutableList().apply {
                while (size < 4) add(null)
                this[index] = snapped
            }
            flow.update { it.copy(hotCues = updated) }
            scope.launch {
                repository?.saveHotCues(track.id, updated)
            }
        } else {
            seek(deckId, existing)
            if (!state.playing) {
                flow.update { it.copy(cueSec = existing) }
            }
        }
    }

    fun clearHotCue(deckId: DeckId, index: Int) {
        if (index !in 0..3) return
        val flow = stateFlow(deckId)
        val track = flow.value.track ?: return
        val updated = flow.value.hotCues.toMutableList().apply {
            while (size < 4) add(null)
            this[index] = null
        }
        flow.update { it.copy(hotCues = updated) }
        scope.launch {
            repository?.saveHotCues(track.id, updated)
        }
    }

    fun setStemMode(deckId: DeckId, mode: StemMode) {
        stateFlow(deckId).update { it.copy(stem = mode) }
        if (mode != StemMode.AUTO) {
            slot(deckId).autoStemEffective = mode
        } else {
            syncAutoStems()
        }
        applyDeckAudioParams(deckId)
    }

    fun setFxEcho(deckId: DeckId, enabled: Boolean) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        flow.update { it.copy(fx = it.fx.copy(echo = enabled)) }
        refreshFxModulation(deckId, s)
    }

    fun setFxFreeze(deckId: DeckId, enabled: Boolean) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        flow.update { it.copy(fx = it.fx.copy(freeze = enabled)) }
        refreshFxModulation(deckId, s)
    }

    fun setFxWash(deckId: DeckId, enabled: Boolean) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        flow.update { it.copy(fx = it.fx.copy(wash = enabled)) }
        try {
            s.reverb?.let { rev ->
                rev.preset = if (enabled) PresetReverb.PRESET_LARGEHALL else PresetReverb.PRESET_NONE
                rev.enabled = enabled
            }
        } catch (_: Throwable) {
        }
        applyDeckAudioParams(deckId)
    }

    fun setFxSweep(deckId: DeckId, enabled: Boolean) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        s.sweepJob?.cancel()
        flow.update { it.copy(fx = it.fx.copy(sweep = enabled)) }

        if (!enabled) {
            setFilter(deckId, 0f)
            return
        }

        val state = flow.value
        val bpm = (state.track?.bpm ?: 120f) * state.rate
        val twoBarMs = ((8f * 60f / max(40f, bpm)) * 1000f).toLong().coerceIn(1200L, 4000L)
        s.sweepJob = scope.launch {
            val startMs = System.currentTimeMillis()
            while (isActive && flow.value.fx.sweep) {
                val u = ((System.currentTimeMillis() - startMs).toFloat() / twoBarMs).coerceIn(0f, 1f)
                setFilter(deckId, -0.85f + u * 1.75f)
                if (u >= 1f) break
                delay(25L)
            }
        }
    }

    fun setFxRoll(deckId: DeckId, enabled: Boolean, beats: Float = 0.25f) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        val state = flow.value
        val track = state.track ?: return

        if (enabled && state.playing) {
            val beatPeriod = 60f / max(40f, track.bpm)
            val rollLen = (beats.coerceIn(0.0625f, 2f)) * beatPeriod
            val pos = state.positionSec
            s.slipAnchorAtMs = System.currentTimeMillis()
            s.slipAnchorPosSec = pos
            s.rollAnchorPosSec = pos
            s.loopStartSec = pos
            s.loopEndSec = min(state.durationSec, pos + rollLen)
            flow.update { it.copy(fx = it.fx.copy(roll = true, rollBeats = beats)) }
        } else {
            val wasRolling = state.fx.roll && s.rollAnchorPosSec != null
            s.rollAnchorPosSec = null
            if (state.loopBars == null) {
                s.loopStartSec = null
                s.loopEndSec = null
            }
            flow.update { it.copy(fx = it.fx.copy(roll = false, rollBeats = null)) }
            if (wasRolling && s.slipAnchorAtMs > 0L && state.playing) {
                val elapsed = (System.currentTimeMillis() - s.slipAnchorAtMs) / 1000f
                val target = s.slipAnchorPosSec + elapsed * state.rate
                s.slipAnchorAtMs = 0L
                seek(deckId, target)
            }
        }
    }

    fun triggerBrake(deckId: DeckId, beats: Float = 2f) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        val state = flow.value
        if (!state.playing || state.track == null) return

        s.brakeJob?.cancel()
        val origRate = state.rate
        val beatSec = 60f / max(40f, state.track.bpm * origRate)
        val totalMs = (beats * beatSec * 1000f).toLong().coerceIn(300L, 2500L)

        s.brakeJob = scope.launch {
            val startMs = System.currentTimeMillis()
            while (isActive) {
                val u = ((System.currentTimeMillis() - startMs).toFloat() / totalMs).coerceIn(0f, 1f)
                val easedRate = (origRate * (1f - u)).coerceAtLeast(0.15f)
                s.fxGainMod = (1f - u * 0.85f).coerceAtLeast(0.1f)
                s.player?.let { mp ->
                    if (s.prepared && mp.isPlaying) applyPlaybackRateToPlayer(mp, easedRate)
                }
                applyDeckAudioParams(deckId)
                if (u >= 1f) break
                delay(25L)
            }
            s.fxGainMod = 1f
            pause(deckId)
            setRate(deckId, origRate)
            applyDeckAudioParams(deckId)
        }
    }

    private fun refreshFxModulation(deckId: DeckId, s: DeckSlot) {
        s.fxLoopJob?.cancel()
        val state = stateFlow(deckId).value
        if (!state.fx.echo && !state.fx.freeze) {
            s.fxGainMod = 1f
            applyDeckAudioParams(deckId)
            return
        }

        val bpm = (state.track?.bpm ?: 120f) * state.rate
        val beatMs = ((60f / max(40f, bpm)) * 1000f).toLong()
        val periodMs = if (state.fx.freeze) (beatMs * 0.5f).toLong() else (beatMs * 0.75f).toLong()

        s.fxLoopJob = scope.launch {
            var step = 0
            while (isActive && (stateFlow(deckId).value.fx.echo || stateFlow(deckId).value.fx.freeze)) {
                val cur = stateFlow(deckId).value
                if (cur.fx.freeze && cur.playing) {
                    val anchor = s.rollAnchorPosSec ?: cur.positionSec.also { s.rollAnchorPosSec = it }
                    seek(deckId, anchor)
                    s.fxGainMod = if (step % 2 == 0) 0.92f else 0.72f
                } else if (cur.fx.echo) {
                    s.fxGainMod = if (step % 2 == 0) 1.0f else 0.62f
                }
                applyDeckAudioParams(deckId)
                step++
                delay(periodMs.coerceIn(120L, 1200L))
            }
            s.rollAnchorPosSec = null
            s.fxGainMod = 1f
            applyDeckAudioParams(deckId)
        }
    }

    fun setAutoDjEnabled(enabled: Boolean) {
        _autoDjEnabled.value = enabled
        autoMixRequestedForPos = false
        if (!enabled) {
            slotA.preloadedAsNext = false
            slotB.preloadedAsNext = false
            slotA.easeTempoJob?.cancel()
            slotB.easeTempoJob?.cancel()
        }
    }

    fun setVibe(vibe: Vibe) {
        _vibe.value = vibe
    }

    fun setMixStyle(style: MixStyle) {
        _mixStyle.value = style
    }

    fun mixNow(nextTrack: Track? = null, style: MixStyle? = null) {
        val active = resolveLiveDeck() ?: DeckId.A
        val incoming = otherDeck(active)
        val effectiveStyle = style ?: _mixStyle.value

        scope.launch {
            if (nextTrack != null) {
                loadTrack(incoming, nextTrack)
            }
            if (stateFlow(incoming).value.track == null) return@launch
            triggerTransition(active, incoming, effectiveStyle)
        }
    }

    fun triggerTransition(fromDeck: DeckId, toDeck: DeckId, style: MixStyle = _mixStyle.value) {
        val outState = stateFlow(fromDeck).value
        val inState = stateFlow(toDeck).value
        val inTrack = inState.track ?: return

        transitionJob?.cancel()
        val outSlot = slot(fromDeck)
        val inSlot = slot(toDeck)
        val chosenStyle = DjMath.pickSmartMixStyle(outState.track, inTrack, style)

        transitionJob = scope.launch {
            outSlot.easeTempoJob?.cancel()
            inSlot.easeTempoJob?.cancel()
            val startXfade = if (fromDeck == DeckId.A) 0f else 1f
            val endXfade = if (toDeck == DeckId.A) 0f else 1f

            val inStartRatio = when (chosenStyle) {
                MixStyle.QUICK_CUT -> 0.90f
                MixStyle.LOOP_ROLL -> 0.85f
                MixStyle.BRAKE -> 0.50f
                MixStyle.ECHO_OUT, MixStyle.WASH_OUT -> 0.25f
                else -> 0.0f
            }

            if (outState.track != null && inStartRatio < 0.75f) {
                sync(toDeck)
            }

            var incomingStarted = inState.playing
            fun ensureIncomingStarted() {
                if (!incomingStarted) {
                    incomingStarted = true
                    val entryPos = (inTrack.hotCues.firstOrNull() ?: 0f)
                        .coerceIn(0f, max(0f, inState.durationSec - 10f))
                    seek(toDeck, entryPos)
                    play(toDeck)
                }
            }

            if (inStartRatio <= 0.01f) {
                ensureIncomingStarted()
            }
            onTransitionStarted?.invoke(fromDeck, toDeck, outState.track, inTrack)

            val bars = when (chosenStyle) {
                MixStyle.QUICK_CUT, MixStyle.LOOP_ROLL -> 4
                MixStyle.BRAKE -> 2
                MixStyle.ECHO_OUT, MixStyle.WASH_OUT -> 8
                MixStyle.LONG_BLEND -> 24
                MixStyle.FADE_OUT -> 8
                else -> 16
            }
            val bpm = ((outState.track?.bpm ?: inTrack.bpm) * outState.rate).coerceAtLeast(50f)
            val barMs = (4f * 60f / bpm) * 1000f
            val durationMs = (bars * barMs).toLong().coerceIn(2200L, 28000L)

            if (chosenStyle == MixStyle.WASH_OUT) setFxWash(fromDeck, true)
            if (chosenStyle == MixStyle.ECHO_OUT) setFxEcho(fromDeck, true)

            var rollPhase = 0
            var brakeTriggered = false
            val startTime = System.currentTimeMillis()
            while (isActive) {
                val u = ((System.currentTimeMillis() - startTime).toFloat() / durationMs).coerceIn(0f, 1f)
                val smoothU = u * u * (3f - 2f * u)
                _autoTransitionProgress.value = u

                if (u >= inStartRatio) {
                    ensureIncomingStarted()
                }

                when (chosenStyle) {
                    MixStyle.QUICK_CUT -> {
                        setFilter(fromDeck, u * 0.65f)
                        setCrossfader(if (u >= inStartRatio) endXfade else startXfade)
                    }
                    MixStyle.LOOP_ROLL -> {
                        setFilter(fromDeck, u * 0.78f)
                        if (u >= 0.50f && u < inStartRatio && rollPhase == 0) {
                            rollPhase = 1
                            setFxRoll(fromDeck, true, 0.5f)
                        } else if (u >= 0.72f && u < inStartRatio && rollPhase == 1) {
                            rollPhase = 2
                            setFxRoll(fromDeck, false)
                            setFxRoll(fromDeck, true, 0.25f)
                        } else if (u >= inStartRatio && rollPhase in 1..2) {
                            rollPhase = 3
                            setFxRoll(fromDeck, false)
                        }
                        setCrossfader(if (u >= inStartRatio) endXfade else startXfade)
                    }
                    MixStyle.BRAKE -> {
                        if (u >= 0.12f && !brakeTriggered && stateFlow(fromDeck).value.playing) {
                            brakeTriggered = true
                            triggerBrake(fromDeck, 1.5f)
                        }
                        setCrossfader(if (u >= inStartRatio) endXfade else startXfade)
                    }
                    MixStyle.ECHO_OUT, MixStyle.WASH_OUT -> {
                        if (u < inStartRatio) {
                            val preT = u / max(0.05f, inStartRatio)
                            setEq(fromDeck, low = -0.70f * preT)
                            setFilter(fromDeck, 0.55f * preT)
                            setCrossfader(startXfade)
                        } else {
                            val postT = ((u - inStartRatio) / (1f - inStartRatio)).coerceIn(0f, 1f)
                            val postSmooth = postT * postT * (3f - 2f * postT)
                            setCrossfader(startXfade + (endXfade - startXfade) * postSmooth)
                            setEq(fromDeck, low = -0.85f)
                            setEq(toDeck, low = 0f, mid = 0f, high = 0f)
                        }
                    }
                    MixStyle.FILTER_FADE -> {
                        val swapT = ((u - 0.44f) / 0.14f).coerceIn(0f, 1f)
                        setFilter(fromDeck, u * 0.88f)
                        setFilter(toDeck, -(1f - u) * 0.58f)
                        setEq(fromDeck, low = -0.95f * swapT)
                        setEq(toDeck, low = -0.95f * (1f - swapT))
                        setCrossfader(startXfade + (endXfade - startXfade) * smoothU)
                    }
                    MixStyle.LONG_BLEND -> {
                        val swapT = ((u - 0.45f) / 0.12f).coerceIn(0f, 1f)
                        val inHighT = (u / 0.46f).coerceIn(0f, 1f)
                        val outHighT = ((u - 0.54f) / 0.46f).coerceIn(0f, 1f)
                        setEq(fromDeck, low = -0.95f * swapT, high = -0.55f * outHighT)
                        setEq(toDeck, low = -0.95f * (1f - swapT), mid = -0.18f * (1f - swapT), high = -0.38f * (1f - inHighT))
                        setCrossfader(startXfade + (endXfade - startXfade) * smoothU)
                    }
                    else -> {
                        // SMART_FADE / FADE_OUT: equal-power S-curve + 1-bar vocal-safe bass swap
                        val swapT = ((u - 0.43f) / 0.14f).coerceIn(0f, 1f)
                        val inHighT = (u / 0.45f).coerceIn(0f, 1f)
                        val outHighT = ((u - 0.56f) / 0.44f).coerceIn(0f, 1f)
                        setEq(fromDeck, low = -0.95f * swapT, high = -0.45f * outHighT)
                        setEq(toDeck, low = -0.95f * (1f - swapT), mid = -0.22f * (1f - swapT), high = -0.32f * (1f - inHighT))
                        setCrossfader(startXfade + (endXfade - startXfade) * smoothU)
                    }
                }

                if (u >= 1f) break
                delay(30L)
            }

            ensureIncomingStarted()
            setCrossfader(endXfade)
            setFilter(fromDeck, 0f)
            setFilter(toDeck, 0f)
            setEq(fromDeck, high = 0f, mid = 0f, low = 0f)
            setEq(toDeck, high = 0f, mid = 0f, low = 0f)
            setFxWash(fromDeck, false)
            setFxEcho(fromDeck, false)
            if (chosenStyle == MixStyle.LOOP_ROLL) setFxRoll(fromDeck, false)

            outSlot.autoDuckGain = 1f
            inSlot.autoDuckGain = 1f
            outSlot.preloadedAsNext = false
            inSlot.preloadedAsNext = false
            pause(fromDeck)
            _liveDeckId.value = toDeck
            _autoTransitionProgress.value = null
            autoMixRequestedForPos = false
            easeTempoHome(toDeck)
            onTransitionCompleted?.invoke(fromDeck, toDeck)
        }
    }

    /** Gently drifts a synced deck back toward its native 1.00x tempo over bars, like Desktop AutoDJ. */
    private fun easeTempoHome(deckId: DeckId) {
        val s = slot(deckId)
        s.easeTempoJob?.cancel()
        s.easeTempoJob = scope.launch {
            delay(4000L)
            while (isActive) {
                val cur = stateFlow(deckId).value
                if (!cur.playing || transitionJob?.isActive == true) break
                val r = cur.rate
                val diff = 1f - r
                if (abs(diff) <= 0.002f) {
                    setRate(deckId, 1f)
                    break
                }
                val step = if (diff > 0f) min(0.004f, diff) else -min(0.004f, -diff)
                setRate(deckId, r + step)
                val barMs = ((4f * 60f / max(50f, cur.track?.bpm ?: 120f)) * 1000f).toLong().coerceIn(1500L, 4000L)
                delay(barMs)
            }
        }
    }

    private fun tickEngine() {
        val nowMs = System.currentTimeMillis()
        updateDeckTick(DeckId.A, nowMs)
        updateDeckTick(DeckId.B, nowMs)
        updateVuMetering()
        checkAutoDjTrigger()
    }

    private fun updateDeckTick(deckId: DeckId, nowMs: Long) {
        val s = slot(deckId)
        val flow = stateFlow(deckId)
        val state = flow.value
        if (!state.playing) {
            s.lastSimTickMs = nowMs
            return
        }

        val pos = if (s.prepared && s.player != null) {
            readAccuratePositionSec(deckId)
        } else {
            val dtSec = ((nowMs - s.lastSimTickMs).coerceIn(0L, 250L)) / 1000f
            s.lastSimTickMs = nowMs
            (state.positionSec + dtSec * state.rate).coerceAtMost(max(0f, state.durationSec))
        }

        val loopStart = s.loopStartSec
        val loopEnd = s.loopEndSec
        if (loopStart != null && loopEnd != null && loopEnd > loopStart && pos >= loopEnd) {
            seek(deckId, loopStart)
            return
        }

        if (state.durationSec > 0f && pos >= state.durationSec - 0.05f && !s.prepared) {
            scope.launch { handlePlaybackCompleted(deckId) }
            return
        }

        if (abs(pos - state.positionSec) > 0.005f) {
            flow.update { it.copy(positionSec = pos) }
        }
    }

    private fun readAccuratePositionSec(deckId: DeckId): Float {
        val s = slot(deckId)
        val state = stateFlow(deckId).value
        val mp = s.player
        return if (mp != null && s.prepared) {
            runCatching { (mp.currentPosition / 1000f).coerceIn(0f, max(0f, state.durationSec)) }
                .getOrDefault(state.positionSec)
        } else {
            state.positionSec
        }
    }

    private suspend fun handlePlaybackCompleted(deckId: DeckId) {
        val flow = stateFlow(deckId)
        val dur = flow.value.durationSec
        flow.update { it.copy(playing = false, positionSec = dur) }
        syncAutoStems()
        updateMasterBpm()
        onDeckEnded?.invoke(deckId)
    }

    private fun updateVuMetering() {
        val (xfA, xfB) = DjMath.computeCrossfaderGains(_crossfader.value)
        val master = _masterVolume.value

        val rawA = computeDeckInstantLevel(DeckId.A, xfA, master)
        val rawB = computeDeckInstantLevel(DeckId.B, xfB, master)
        val combined = min(1.05f, rawA + rawB * 0.85f)

        val prev = _vuLevels.value
        val smoothA = if (rawA > prev.deckA) rawA else prev.deckA * 0.84f + rawA * 0.16f
        val smoothB = if (rawB > prev.deckB) rawB else prev.deckB * 0.84f + rawB * 0.16f
        val smoothMaster = if (combined > prev.peak) combined else prev.peak * 0.82f + combined * 0.18f

        val left = (smoothMaster * 0.98f).coerceIn(0f, 1f)
        val right = (smoothMaster * 0.94f + (smoothB - smoothA) * 0.04f).coerceIn(0f, 1f)

        _vuLevels.value = VuLevels(
            left = left,
            right = right,
            deckA = smoothA.coerceIn(0f, 1f),
            deckB = smoothB.coerceIn(0f, 1f),
            peak = smoothMaster.coerceIn(0f, 1f),
            clip = combined >= 0.97f,
        )
        _vuLevel.value = smoothMaster.coerceIn(0f, 1f)
    }

    private fun computeDeckInstantLevel(deckId: DeckId, xfGain: Float, master: Float): Float {
        val state = stateFlow(deckId).value
        if (!state.playing || state.track == null) return 0f
        val peaks = state.peaks
        val peakSample = if (peaks.isNotEmpty() && state.durationSec > 0f) {
            val idx = ((state.positionSec / state.durationSec) * peaks.size)
                .toInt()
                .coerceIn(0, peaks.size - 1)
            peaks[idx]
        } else {
            state.track.energy.coerceIn(0.25f, 0.9f)
        }
        val beatHz = max(40f, state.track.bpm * state.rate) / 60f
        val beatPulse = 0.85f + 0.15f * abs(sin(state.positionSec * beatHz * Math.PI)).toFloat()
        val vol = state.volume * state.volume * state.gain * xfGain * master * slot(deckId).fxGainMod
        return (peakSample * beatPulse * vol).coerceIn(0f, 1.05f)
    }

    private fun checkAutoDjTrigger() {
        if (!_autoDjEnabled.value || transitionJob?.isActive == true) return
        val liveId = resolveLiveDeck() ?: return
        val liveState = stateFlow(liveId).value
        val track = liveState.track ?: return
        if (!liveState.playing || liveState.durationSec <= 10f) return

        val otherId = otherDeck(liveId)
        val otherState = stateFlow(otherId).value
        val otherSlot = slot(otherId)
        val effectiveStyle = DjMath.pickSmartMixStyle(track, otherState.track, _mixStyle.value)
        val requiredHeadroom = when (effectiveStyle) {
            MixStyle.QUICK_CUT, MixStyle.LOOP_ROLL, MixStyle.BRAKE -> 11f
            MixStyle.ECHO_OUT, MixStyle.WASH_OUT -> 16f
            MixStyle.LONG_BLEND -> 28f
            else -> 20f
        }
        val safeMax = max(9f, liveState.durationSec - min(requiredHeadroom, liveState.durationSec * 0.40f))
        val triggerSec = when (_mixStyle.value) {
            MixStyle.QUICK_CUT -> min(track.outroStartSec, liveState.durationSec * 0.55f).coerceIn(8f, safeMax)
            else -> track.outroStartSec.coerceIn(8f, safeMax)
        }
        if (liveState.positionSec >= triggerSec && !autoMixRequestedForPos) {
            autoMixRequestedForPos = true
            if (otherSlot.preloadedAsNext && otherState.track != null) {
                triggerTransition(liveId, otherId, effectiveStyle)
            } else {
                onAutoMixNeeded?.invoke(liveId, otherId)
            }
        }
    }

    private fun resolveLiveDeck(): DeckId? {
        val aPlay = _deckAState.value.playing
        val bPlay = _deckBState.value.playing
        return when {
            aPlay && !bPlay -> DeckId.A
            bPlay && !aPlay -> DeckId.B
            aPlay && bPlay -> if (_crossfader.value <= 0.5f) DeckId.A else DeckId.B
            else -> _liveDeckId.value
        }
    }

    private fun updateMasterBpm() {
        val live = resolveLiveDeck()
        val liveState = when (live) {
            DeckId.A -> _deckAState.value
            DeckId.B -> _deckBState.value
            null -> _deckAState.value.takeIf { it.track != null } ?: _deckBState.value
        }
        val bpm = liveState.track?.let { it.bpm * liveState.rate } ?: 120f
        _masterBpm.value = bpm
    }

    private fun syncAutoPitchIfNeeded() {
        val a = _deckAState.value
        val b = _deckBState.value
        val aTrack = a.track ?: return
        val bTrack = b.track ?: return

        val leader = when {
            a.playing && !b.playing -> a
            b.playing && !a.playing -> b
            _liveDeckId.value == DeckId.B -> b
            else -> a
        }
        val follower = if (leader.id == DeckId.A) b else a
        val followerTrack = if (follower.id == DeckId.A) aTrack else bTrack
        val leaderTrack = if (leader.id == DeckId.A) aTrack else bTrack
        if (!follower.autoPitch) return

        val targetRate = DjMath.smartPitchRatio(leaderTrack.bpm * leader.rate, followerTrack.bpm)
        if (abs(targetRate - follower.rate) > 0.002f) {
            setRate(follower.id, targetRate)
        }
    }

    private fun syncAutoStems() {
        val a = _deckAState.value
        val b = _deckBState.value
        val bothPlaying = a.playing && b.playing && a.track != null && b.track != null
        if (!bothPlaying) {
            if (a.stem == StemMode.AUTO) slotA.autoStemEffective = StemMode.FULL
            if (b.stem == StemMode.AUTO) slotB.autoStemEffective = StemMode.FULL
            return
        }
        val live = resolveLiveDeck() ?: DeckId.A
        if (live == DeckId.A) {
            if (a.stem == StemMode.AUTO) slotA.autoStemEffective = StemMode.FULL
            if (b.stem == StemMode.AUTO) slotB.autoStemEffective = StemMode.INST
        } else {
            if (b.stem == StemMode.AUTO) slotB.autoStemEffective = StemMode.FULL
            if (a.stem == StemMode.AUTO) slotA.autoStemEffective = StemMode.INST
        }
    }

    private fun applyDeckAudioParams(deckId: DeckId) {
        val s = slot(deckId)
        val state = stateFlow(deckId).value
        val (xfA, xfB) = DjMath.computeCrossfaderGains(_crossfader.value)
        val xfGain = if (deckId == DeckId.A) xfA else xfB
        val faderSquared = state.volume * state.volume
        val master = _masterVolume.value
        val totalVol = (faderSquared * state.gain * xfGain * master * s.autoDuckGain * s.fxGainMod * voiceDuckGain)
            .coerceIn(0f, 1f)

        try {
            if (s.prepared) {
                s.player?.setVolume(totalVol, totalVol)
            }
        } catch (_: Throwable) {
        }

        val eq = s.equalizer ?: return
        try {
            val range = eq.bandLevelRange
            val minMb = range[0].toInt()
            val maxMb = range[1].toInt()
            val effectiveStem = if (state.stem == StemMode.AUTO) s.autoStemEffective else state.stem
            val (stemEq, stemFilter, _) = stemProfileEq(effectiveStem)

            val combinedHigh = (state.eq.high + stemEq.high).coerceIn(-1f, 1f)
            val combinedMid = (state.eq.mid + stemEq.mid).coerceIn(-1f, 1f)
            val combinedLow = (state.eq.low + stemEq.low).coerceIn(-1f, 1f)
            val combinedFilter = (state.filter + stemFilter).coerceIn(-1f, 1f)

            val bands = eq.numberOfBands.toInt()
            for (b in 0 until bands) {
                val band = b.toShort()
                val freqMhz = eq.getCenterFreq(band)
                var norm = when {
                    freqMhz <= 300_000 -> combinedLow
                    freqMhz <= 3_000_000 -> combinedMid
                    else -> combinedHigh
                }
                // Apply bipolar LP (<0) / HP (>0) filter curve
                if (combinedFilter < -0.02f && freqMhz > 500_000) {
                    norm -= abs(combinedFilter) * (if (freqMhz > 2_500_000) 1.0f else 0.55f)
                } else if (combinedFilter > 0.02f && freqMhz < 1_500_000) {
                    norm -= combinedFilter * (if (freqMhz < 350_000) 1.0f else 0.55f)
                }
                norm = norm.coerceIn(-1f, 1f)
                val targetMb = if (norm >= 0f) {
                    (norm * maxMb).toInt()
                } else {
                    (abs(norm).pow(1.3f) * minMb).toInt()
                }.coerceIn(minMb, maxMb)
                eq.setBandLevel(band, targetMb.toShort())
            }
        } catch (_: Throwable) {
        }
    }

    private fun applyPlaybackRateToPlayer(mp: MediaPlayer, rate: Float) {
        try {
            val params: PlaybackParams = mp.playbackParams
            params.speed = rate.coerceIn(0.5f, 2.0f)
            params.pitch = 1.0f
            mp.playbackParams = params
        } catch (_: Throwable) {
        }
    }

    private fun snapToDownbeat(track: Track?, posSec: Float): Float {
        if (track == null || track.bpm <= 0f) return posSec.coerceAtLeast(0f)
        val beat = 60f / track.bpm
        val snapped = floor((posSec / beat).toDouble()).toFloat() * beat
        return snapped.coerceIn(0f, max(0f, track.durationSec - 0.1f))
    }

    private fun safeReleasePlayer(mp: MediaPlayer?) {
        if (mp == null) return
        try {
            if (mp.isPlaying) mp.stop()
        } catch (_: Throwable) {
        }
        try {
            mp.release()
        } catch (_: Throwable) {
        }
    }

    private fun releaseSlotAudio(s: DeckSlot) {
        try {
            s.equalizer?.release()
        } catch (_: Throwable) {
        }
        try {
            s.reverb?.release()
        } catch (_: Throwable) {
        }
        s.equalizer = null
        s.reverb = null
        safeReleasePlayer(s.player)
        s.player = null
        s.prepared = false
    }

    fun release() {
        transitionJob?.cancel()
        voiceJob?.cancel()
        voiceToken++
        voiceDuckGain = 1f
        safeReleasePlayer(voicePlayer)
        voicePlayer = null
        safeReleasePlayer(sfxPlayer)
        sfxPlayer = null
        runCatching {
            ttsEngine?.stop()
            ttsEngine?.shutdown()
        }
        ttsEngine = null
        ttsReady = false
        tickerJob.cancel()
        slotA.sweepJob?.cancel()
        slotA.fxLoopJob?.cancel()
        slotA.brakeJob?.cancel()
        slotA.easeTempoJob?.cancel()
        slotB.sweepJob?.cancel()
        slotB.fxLoopJob?.cancel()
        slotB.brakeJob?.cancel()
        slotB.easeTempoJob?.cancel()
        releaseSlotAudio(slotA)
        releaseSlotAudio(slotB)
        scope.cancel()
    }

    companion object {
        fun computeAutoGainDb(loudnessDb: Float?): Float = DjMath.computeAutoGainDb(loudnessDb)

        fun computeAutoGain(loudnessDb: Float?): Float = DjMath.computeAutoGain(loudnessDb)

        fun computeEqualPowerCrossfader(crossfader: Float): Pair<Float, Float> =
            DjMath.computeCrossfaderGains(crossfader)

        /** Maps each StemMode to (EqState offsets, filter offset, display label). */
        fun stemProfileEq(mode: StemMode): Triple<EqState, Float, String> = when (mode) {
            StemMode.DRUMS -> Triple(EqState(high = 0.30f, mid = -0.90f, low = 0.35f), 0f, "DRUMS")
            StemMode.BASS -> Triple(EqState(high = -1.0f, mid = -0.85f, low = 0.55f), -0.68f, "BASS")
            StemMode.VOX -> Triple(EqState(high = -0.35f, mid = 0.45f, low = -1.0f), 0.45f, "VOX")
            StemMode.INST -> Triple(EqState(high = 0.10f, mid = -0.68f, low = 0.25f), 0f, "INST")
            StemMode.FULL, StemMode.AUTO -> Triple(EqState(0f, 0f, 0f), 0f, "FULL")
        }
    }
}
