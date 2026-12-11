package com.nqdj.app

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.nqdj.app.ai.NqDjStandaloneAi
import com.nqdj.app.ai.YouTubeBraveEngine
import com.nqdj.app.audio.NativeDjEngine
import com.nqdj.app.data.NqDjRepository
import com.nqdj.app.model.DeckId
import com.nqdj.app.model.MixStyle
import com.nqdj.app.model.Track
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.io.FileOutputStream
import kotlin.math.PI
import kotlin.math.sin

@RunWith(AndroidJUnit4::class)
class DeviceVerificationTest {

    private fun writeTestToneWav(file: File, durationSec: Int = 6, freqHz: Double = 220.0) {
        val sampleRate = 22050
        val totalSamples = sampleRate * durationSec
        val dataBytes = totalSamples * 2
        FileOutputStream(file).use { out ->
            fun le32(v: Int) = byteArrayOf(
                (v and 0xff).toByte(),
                ((v ushr 8) and 0xff).toByte(),
                ((v ushr 16) and 0xff).toByte(),
                ((v ushr 24) and 0xff).toByte(),
            )
            fun le16(v: Int) = byteArrayOf((v and 0xff).toByte(), ((v ushr 8) and 0xff).toByte())
            out.write("RIFF".toByteArray())
            out.write(le32(36 + dataBytes))
            out.write("WAVEfmt ".toByteArray())
            out.write(le32(16))
            out.write(le16(1))
            out.write(le16(1))
            out.write(le32(sampleRate))
            out.write(le32(sampleRate * 2))
            out.write(le16(2))
            out.write(le16(16))
            out.write("data".toByteArray())
            out.write(le32(dataBytes))
            val pcm = ByteArray(dataBytes)
            for (i in 0 until totalSamples) {
                val v = (sin(2.0 * PI * freqHz * i / sampleRate) * 14000.0).toInt().toShort()
                pcm[i * 2] = (v.toInt() and 0xff).toByte()
                pcm[i * 2 + 1] = ((v.toInt() ushr 8) and 0xff).toByte()
            }
            out.write(pcm)
        }
    }

    @Test
    fun realPhone_youtubeMusicSearchAndBraveChromiumExtractionPlayOnDeck() = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assertTrue("Expected standalone AI keys compiled in", NqDjStandaloneAi.hasAiKeys())

        // 1. Live YouTube Music search from the phone itself
        val ytmResults = NqDjStandaloneAi.searchYouTubeMusicDirect("kabza de small", limit = 5)
        assertTrue("YouTube Music search returned 0 results", ytmResults.isNotEmpty())
        val first = ytmResults.first()
        assertNotNull("Expected watch URL", first.url)

        // 2. Live Brave Chromium WebView extraction & container verification on Galaxy A25
        val resolvedPath = NqDjStandaloneAi.resolveYouTubeDirectAudioUrl(first.url!!, context = ctx)
        assertNotNull("Brave WebView extraction returned null for ${first.title} (${first.url})", resolvedPath)
        val audioFile = File(resolvedPath!!)
        assertTrue("Resolved audio file missing or too small: ${audioFile.length()}", audioFile.exists() && audioFile.length() > 8192L)

        // 3. Load into NativeDjEngine + MediaPlayer on the real phone
        val repo = NqDjRepository(ctx)
        val engine = NativeDjEngine(ctx, repo)
        try {
            val track = Track(
                id = -9001L,
                title = first.title,
                artist = first.artist,
                genre = "Amapiano",
                bpm = 113f,
                camelot = "8A",
                energy = 0.72f,
                durationSec = first.durationSec.takeIf { it > 10f } ?: 210f,
                introEndSec = 24f,
                outroStartSec = 180f,
                uri = audioFile.absolutePath,
                source = "youtube_music",
            )
            engine.loadTrack(DeckId.A, track)
            val stateA = engine.deckAState.value
            assertFalse(stateA.loading)
            assertTrue("Expected real MediaPlayer duration > 10s, got ${stateA.durationSec}", stateA.durationSec > 10f)
            assertTrue("Expected decoded waveform peaks", stateA.peaks.isNotEmpty())
            assertTrue(
                "Outro (${stateA.track?.outroStartSec}) must be before real duration (${stateA.durationSec})",
                (stateA.track?.outroStartSec ?: 999f) < stateA.durationSec,
            )
            engine.setMasterVolume(0.05f) // Keep test quiet on phone speaker
            engine.play(DeckId.A)
            kotlinx.coroutines.delay(450L)
            assertTrue("Expected Deck A MediaPlayer playing", engine.deckAState.value.playing)
            engine.pause(DeckId.A)
        } finally {
            engine.release()
        }
    }

    @Test
    fun realPhone_autoMixTransitionsCleanlyBetweenDecksWithoutLooping() = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val f1 = File(ctx.cacheDir, "test_mix_1.wav").also { writeTestToneWav(it, 24, 220.0) }
        val f2 = File(ctx.cacheDir, "test_mix_2.wav").also { writeTestToneWav(it, 24, 330.0) }
        val repo = NqDjRepository(ctx)
        val engine = NativeDjEngine(ctx, repo)
        try {
            engine.setMasterVolume(0.05f)
            // 160 BPM -> 1 bar = 1.5s, QUICK_CUT = 4 bars = 6.0s; real outro trigger at 9s of 24s
            val t1 = Track(101L, "Tone 1", "NQ", "Amapiano", 160f, "8A", 0.7f, 24f, 2f, 9f, uri = f1.absolutePath)
            val t2 = Track(102L, "Tone 2", "NQ", "Amapiano", 160f, "9A", 0.75f, 24f, 2f, 12f, uri = f2.absolutePath)

            var completedCleared: DeckId? = null
            var completedLive: DeckId? = null
            engine.onTransitionCompleted = { cleared, live ->
                completedCleared = cleared
                completedLive = live
            }

            engine.loadTrack(DeckId.A, t1, asNextPreload = false)
            engine.loadTrack(DeckId.B, t2, asNextPreload = true)
            engine.setMixStyle(MixStyle.QUICK_CUT)
            engine.setCrossfader(0f)
            engine.setAutoDjEnabled(true)

            val realOutro = engine.deckAState.value.track?.outroStartSec ?: 13.2f
            engine.play(DeckId.A)
            engine.seek(DeckId.A, (realOutro - 0.7f).coerceAtLeast(1f))

            // Wait for automatic outro trigger (~0.7s) + 4-bar QUICK_CUT transition (~6.0s)
            var waited = 0L
            while (completedLive == null && waited < 15_000L) {
                kotlinx.coroutines.delay(200L)
                waited += 200L
            }
            assertEquals("Expected transition from A->B cleanly (pos=${engine.deckAState.value.positionSec}, outro=$realOutro, prog=${engine.autoTransitionProgress.value})", DeckId.A, completedCleared)
            assertEquals(DeckId.B, completedLive)
            assertEquals(1.0f, engine.crossfader.value, 0.05f)
            assertFalse(engine.isPreloadedAsNext(DeckId.B))
            assertTrue(engine.deckBState.value.playing)
            assertFalse(engine.deckAState.value.playing)
            engine.pause(DeckId.B)
        } finally {
            engine.release()
            f1.delete()
            f2.delete()
        }
    }
}
