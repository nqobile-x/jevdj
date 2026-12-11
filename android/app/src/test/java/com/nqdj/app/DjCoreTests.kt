package com.nqdj.app

import com.nqdj.app.ai.NqDjStandaloneAi
import com.nqdj.app.ai.YouTubeBraveEngine
import com.nqdj.app.audio.NativeDjEngine
import com.nqdj.app.data.NqDjRepository
import com.nqdj.app.model.DeckId
import com.nqdj.app.model.DjMath
import com.nqdj.app.model.MixStyle
import com.nqdj.app.model.StemMode
import com.nqdj.app.model.Track
import com.nqdj.app.model.Vibe
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.runTest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.abs

class DjCoreTests {

    private fun sampleTrack(
        id: Long = 1L,
        title: String = "Track $id",
        artist: String = "Artist $id",
        genre: String = "Amapiano",
        bpm: Float = 114f,
        camelot: String = "8A",
        energy: Float = 0.65f,
        loudnessDb: Float? = -14.0f,
    ) = Track(
        id = id,
        title = title,
        artist = artist,
        genre = genre,
        bpm = bpm,
        camelot = camelot,
        energy = energy,
        durationSec = 210f,
        introEndSec = 32f,
        outroStartSec = 175f,
        loudnessDb = loudnessDb,
    )

    @Test
    fun autoGain_targetsMinus14DbfsAndClampsBounds() {
        assertEquals(0f, NativeDjEngine.computeAutoGainDb(-14.0f), 0.001f)
        assertEquals(1.0f, NativeDjEngine.computeAutoGain(-14.0f), 0.001f)

        // Quieter track (-16 dBFS -> +2 dB boost ~ 1.2589)
        assertEquals(2.0f, NativeDjEngine.computeAutoGainDb(-16.0f), 0.01f)
        assertEquals(1.2589f, NativeDjEngine.computeAutoGain(-16.0f), 0.01f)

        // Very quiet track (-24 dBFS -> clamped at MAX_AUTO_GAIN = 1.35)
        assertEquals(1.35f, NativeDjEngine.computeAutoGain(-24.0f), 0.001f)
        assertTrue(NativeDjEngine.computeAutoGainDb(-24.0f) < 2.65f)

        // Loud track (-8 dBFS -> -6 dB attenuation ~ 0.501)
        assertEquals(-6.0f, NativeDjEngine.computeAutoGainDb(-8.0f), 0.01f)
        assertEquals(0.5012f, NativeDjEngine.computeAutoGain(-8.0f), 0.01f)

        // Clipping track (0 dBFS -> clamped at MIN_AUTO_GAIN = 0.45)
        assertEquals(0.45f, NativeDjEngine.computeAutoGain(0.0f), 0.001f)

        // Null / NaN safety
        assertEquals(1.0f, NativeDjEngine.computeAutoGain(null), 0.001f)
        assertEquals(0f, NativeDjEngine.computeAutoGainDb(Float.NaN), 0.001f)
    }

    @Test
    fun camelotDistance_handlesRingWrapRelativeKeysAndInvalid() {
        assertEquals(0, DjMath.camelotDistance("8A", "8A"))
        assertEquals(0, DjMath.camelotDistance(" 8a ", "8A"))

        // Adjacent steps + wrap-around 12 <-> 1
        assertEquals(1, DjMath.camelotDistance("8A", "9A"))
        assertEquals(1, DjMath.camelotDistance("12A", "1A"))
        assertEquals(1, DjMath.camelotDistance("1B", "12B"))

        // Relative major/minor
        assertEquals(1, DjMath.camelotDistance("8A", "8B"))

        // Diagonal / distant
        assertEquals(2, DjMath.camelotDistance("8A", "9B"))
        assertEquals(6, DjMath.camelotDistance("1A", "7A"))
        assertEquals(7, DjMath.camelotDistance("1A", "7B"))

        // Invalid input fallback
        assertEquals(6, DjMath.camelotDistance("bad", "8A"))
        assertEquals(6, DjMath.camelotDistance("13A", "8A"))

        assertTrue(DjMath.isCamelotCompatible("12A", "1A"))
        assertTrue(DjMath.isCamelotCompatible("8A", "8B"))
        assertFalse(DjMath.isCamelotCompatible("8A", "10A"))
    }

    @Test
    fun smartCrates_filtersHarmonicEnergyAndGenresAccurately() {
        val tracks = listOf(
            sampleTrack(1, genre = "Amapiano", bpm = 113f, camelot = "8A", energy = 0.35f), // warmup + harmonic
            sampleTrack(2, genre = "Amapiano", bpm = 115f, camelot = "9A", energy = 0.60f), // groove + harmonic
            sampleTrack(3, genre = "Afro House", bpm = 125f, camelot = "8B", energy = 0.85f), // peak (key ok, bpm too fast vs 114)
            sampleTrack(4, genre = "Tech House", bpm = 128f, camelot = "4A", energy = 0.78f), // peak
            sampleTrack(5, genre = "Amapiano", bpm = 114f, camelot = "8B", energy = 0.74f), // peak + harmonic
        )

        val all = DjMath.filterByCrate(tracks, "ALL", "8A", 114f)
        assertEquals(5, all.size)

        val harmonic = DjMath.filterByCrate(tracks, "HARMONIC", "8A", 114f)
        assertEquals(listOf(1L, 2L, 5L), harmonic.map { it.id })

        val warmup = DjMath.filterByCrate(tracks, "WARMUP")
        assertEquals(listOf(1L), warmup.map { it.id })

        val groove = DjMath.filterByCrate(tracks, "GROOVE")
        assertEquals(listOf(2L), groove.map { it.id })

        val peak = DjMath.filterByCrate(tracks, "PEAK")
        assertEquals(listOf(3L, 4L, 5L), peak.map { it.id })

        val amapiano = DjMath.filterByCrate(tracks, "GENRE:Amapiano")
        assertEquals(listOf(1L, 2L, 5L), amapiano.map { it.id })

        val summaries = DjMath.computeSmartCrates(tracks, "8A", 114f)
        assertEquals("ALL", summaries.first().id)
        assertEquals(5, summaries.first().count)
        assertEquals(3, summaries.first { it.id == "HARMONIC" }.count)
        assertEquals(1, summaries.first { it.id == "WARMUP" }.count)
        assertEquals(1, summaries.first { it.id == "GROOVE" }.count)
        assertEquals(3, summaries.first { it.id == "PEAK" }.count)
        assertEquals("GENRE:Amapiano", summaries.first { it.id.startsWith("GENRE:") }.id)
    }

    @Test
    fun crossfader_followsEqualPowerCosSinCurve() {
        val (leftA, leftB) = NativeDjEngine.computeEqualPowerCrossfader(0f)
        assertEquals(1.0f, leftA, 0.0001f)
        assertEquals(0.0f, leftB, 0.0001f)

        val (rightA, rightB) = NativeDjEngine.computeEqualPowerCrossfader(1f)
        assertEquals(0.0f, rightA, 0.0001f)
        assertEquals(1.0f, rightB, 0.0001f)

        val (midA, midB) = NativeDjEngine.computeEqualPowerCrossfader(0.5f)
        assertEquals(0.7071f, midA, 0.001f)
        assertEquals(0.7071f, midB, 0.001f)

        // Constant power invariant: A^2 + B^2 == 1.0 across entire range
        for (step in 0..20) {
            val x = step / 20f
            val (a, b) = DjMath.computeCrossfaderGains(x)
            val powerSum = a * a + b * b
            assertTrue("Power sum at x=$x was $powerSum", abs(powerSum - 1.0f) < 0.001f)
        }
    }

    @Test
    fun repositoryHelpers_normalizeUrlPeaksAndJsonParsingWorkOffline() {
        assertEquals("http://127.0.0.1:8000", NqDjRepository.normalizeBaseUrl(""))
        assertEquals("http://127.0.0.1:8000", NqDjRepository.normalizeBaseUrl("http://127.0.0.1:8000/"))
        assertEquals("http://192.168.0.249:8000", NqDjRepository.normalizeBaseUrl("192.168.0.249:8000/"))
        assertEquals("http://10.0.2.2:8000", NqDjRepository.normalizeBaseUrl("http://10.0.2.2:8000"))
        assertEquals("http://10.0.2.2:8000/api", NqDjRepository.normalizeBaseUrl("http://10.0.2.2:8000/api/"))

        val pcm = ShortArray(480) { idx -> if (idx < 240) 16384 else 32767 }
        val peaks = NqDjRepository.peaksFromPcm16(pcm, bucketCount = 48)
        assertEquals(48, peaks.size)
        assertTrue(peaks.all { it in 0f..1f })
        assertTrue(peaks.last() > peaks.first())

        val procPeaks = NqDjRepository.generateProceduralPeaks(42L, 180f, 0.7f, 120)
        assertEquals(120, procPeaks.size)
        assertTrue(procPeaks.all { it in 0f..1f })

        val trackJson = JSONArray().put(
            JSONObject().apply {
                put("id", 7)
                put("title", "Mnike")
                put("artist", "Tyler ICU")
                put("genre", "Amapiano")
                put("bpm", 113.0)
                put("camelot", "5A")
                put("energy", 0.79)
                put("duration", 240.0)
                put("intro_end", 28.0)
                put("outro_start", 205.0)
                put("loudness_db", -11.5)
                put("source", "audius")
            }
        )
        val parsed = NqDjRepository.parseTracksJson(trackJson, "http://127.0.0.1:8000")
        assertEquals(1, parsed.size)
        assertEquals("Mnike", parsed[0].title)
        assertEquals("http://127.0.0.1:8000/audio/7", parsed[0].uri)
        assertEquals(240, parsed[0].peaks.size)

        val orderJson = JSONObject().put(
            "items",
            JSONArray().put(JSONObject().put("id", 7).put("pos", 0).put("energy", 0.79).put("played", false))
        )
        val queue = NqDjRepository.parseOrderQueueJson(orderJson)
        assertEquals(1, queue.size)
        assertEquals(7L, queue[0].trackId)
    }

    @Test
    fun repositoryParsers_parseStreamResultsAndDjCommandResultsAccurately() {
        val streamsJson = JSONArray()
            .put(
                JSONObject().apply {
                    put("id", "yt_abc123")
                    put("title", "Kabza De Small - Imithandazo")
                    put("artist", "Kabza De Small")
                    put("duration", 342)
                    put("permalink", "https://music.youtube.com/watch?v=abc123")
                    put("platform", "youtube")
                    put("artwork", "https://img.youtube.com/vi/abc123/hqdefault.jpg")
                }
            )
            .put(
                JSONObject().apply {
                    put("id", "tiktok_999")
                    put("title", "Viral Amapiano Flip")
                    put("artist", "DJ NQ")
                    put("duration_sec", 95.5)
                    put("url", "https://www.tiktok.com/@dj/video/999")
                    put("platform", "tiktok")
                    put("artwork_url", "https://cdn.tiktok.com/999.jpg")
                }
            )
            .put(JSONObject().put("id", "")) // blank id ignored

        val streams = NqDjRepository.parseStreamResultsJson(streamsJson)
        assertEquals(2, streams.size)
        assertEquals("yt_abc123", streams[0].id)
        assertEquals("Kabza De Small", streams[0].artist)
        assertEquals(342f, streams[0].durationSec, 0.01f)
        assertEquals("https://music.youtube.com/watch?v=abc123", streams[0].url)
        assertEquals("youtube", streams[0].platform)
        assertEquals("https://img.youtube.com/vi/abc123/hqdefault.jpg", streams[0].artworkUrl)

        assertEquals("tiktok_999", streams[1].id)
        assertEquals(95.5f, streams[1].durationSec, 0.01f)
        assertEquals("https://www.tiktok.com/@dj/video/999", streams[1].url)
        assertEquals("tiktok", streams[1].platform)
        assertEquals("https://cdn.tiktok.com/999.jpg", streams[1].artworkUrl)

        // Flat DjCommandResult JSON format
        val flatCmdJson = JSONObject().apply {
            put("ok", true)
            put("reply", "Sharp NQ, mixing into the next track now.")
            put("action", "mix_now")
            put("audio_url", "/voice/audio/reply_1.wav")
        }
        val flatResult = NqDjRepository.parseDjCommandResultJson(flatCmdJson, "http://127.0.0.1:8000/")
        assertTrue(flatResult.ok)
        assertEquals("Sharp NQ, mixing into the next track now.", flatResult.reply)
        assertEquals("mix_now", flatResult.action)
        assertEquals("http://127.0.0.1:8000/voice/audio/reply_1.wav", flatResult.voiceAudioUrl)
        assertNull(flatResult.trackId)

        // Nested backend /voice/command JSON format with track_id
        val backendCmdJson = JSONObject().apply {
            put("action", "play_track")
            put("track_id", 42L)
            put("heard", "play mnike")
            put(
                "reply",
                JSONObject().apply {
                    put("text", "Dropping Mnike by Tyler ICU.")
                    put("source", "tts")
                    put("audio_url", "/voice/audio/mnike_42.wav")
                }
            )
        }
        val backendResult = NqDjRepository.parseDjCommandResultJson(backendCmdJson, "http://192.168.0.249:8000")
        assertTrue(backendResult.ok)
        assertEquals("Dropping Mnike by Tyler ICU.", backendResult.reply)
        assertEquals("play_track", backendResult.action)
        assertEquals("http://192.168.0.249:8000/voice/audio/mnike_42.wav", backendResult.voiceAudioUrl)
        assertEquals(42L, backendResult.trackId)

        // Null audio_url
        val silentCmdJson = JSONObject().apply {
            put("ok", false)
            put("reply", "Couldn't find that one.")
            put("action", "not_found")
            put("audio_url", JSONObject.NULL)
        }
        val silentResult = NqDjRepository.parseDjCommandResultJson(silentCmdJson, "http://127.0.0.1:8000")
        assertFalse(silentResult.ok)
        assertNull(silentResult.voiceAudioUrl)
    }

    @Test
    fun nativeDjEngine_updatesStateFlowsCuesLoopsAndAutoDjCleanly() = runTest {
        val dispatcher = StandardTestDispatcher(testScheduler)
        val engine = NativeDjEngine(context = null, repository = null, dispatcher = dispatcher)
        try {
            val t1 = sampleTrack(id = 10L, bpm = 114f, camelot = "8A", loudnessDb = -16.0f)
            engine.loadTrack(DeckId.A, t1)

            val stateA = engine.deckAState.value
            assertNotNull(stateA.track)
            assertFalse(stateA.loading)
            assertEquals(1.2589f, stateA.gain, 0.01f)
            assertEquals(114f, engine.masterBpm.value, 0.1f)

            engine.setCrossfader(0.25f)
            assertEquals(0.25f, engine.crossfader.value, 0.001f)

            engine.setEq(DeckId.A, high = 0.5f, low = -0.8f)
            assertEquals(0.5f, engine.deckAState.value.eq.high, 0.001f)
            assertEquals(-0.8f, engine.deckAState.value.eq.low, 0.001f)

            engine.setStemMode(DeckId.A, StemMode.VOX)
            assertEquals(StemMode.VOX, engine.deckAState.value.stem)

            engine.seek(DeckId.A, 42.3f)
            engine.triggerHotCue(DeckId.A, index = 2, setMode = true)
            assertNotNull(engine.deckAState.value.hotCues[2])
            engine.clearHotCue(DeckId.A, index = 2)
            assertNull(engine.deckAState.value.hotCues[2])

            engine.toggleLoop(DeckId.A, 4)
            assertEquals(4, engine.deckAState.value.loopBars)
            engine.toggleLoop(DeckId.A, 4)
            assertNull(engine.deckAState.value.loopBars)

            engine.setAutoDjEnabled(true)
            engine.setVibe(Vibe.PEAK)
            engine.setMixStyle(MixStyle.FILTER_FADE)
            assertTrue(engine.autoDjEnabled.value)
            assertEquals(Vibe.PEAK, engine.vibe.value)
            assertEquals(MixStyle.FILTER_FADE, engine.mixStyle.value)
        } finally {
            engine.release()
        }
    }

    @Test
    fun standaloneAi_parsesCommandsAndExtractsYouTubeVideoIds() {
        val tracks = listOf(
            sampleTrack(1L, title = "Mnike", artist = "Tyler ICU", bpm = 113f),
            sampleTrack(2L, title = "Imithandazo", artist = "Kabza De Small", bpm = 114f),
        )

        val mixCmd = NqDjStandaloneAi.parseCommand("mix next track now", tracks, tracks.first(), "NQ")
        assertEquals("mix_now", mixCmd.action)

        val playCmd = NqDjStandaloneAi.parseCommand("play imithandazo", tracks, tracks.first(), "NQ")
        assertEquals("play_track", playCmd.action)
        assertEquals(2L, playCmd.trackId)

        val peakCmd = NqDjStandaloneAi.parseCommand("turn up the peak energy", tracks, tracks.first(), "NQ")
        assertEquals("vibe", peakCmd.action)
        assertEquals("peak", peakCmd.vibeApi)

        val autoOffCmd = NqDjStandaloneAi.parseCommand("stop auto mode", tracks, tracks.first(), "NQ")
        assertEquals("auto_off", autoOffCmd.action)

        assertEquals("dQw4w9WgXcQ", NqDjStandaloneAi.extractYouTubeVideoId("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5s"))
        assertEquals("dQw4w9WgXcQ", NqDjStandaloneAi.extractYouTubeVideoId("https://youtu.be/dQw4w9WgXcQ"))
        assertEquals("dQw4w9WgXcQ", NqDjStandaloneAi.extractYouTubeVideoId("yt_dQw4w9WgXcQ"))
        assertNull(NqDjStandaloneAi.extractYouTubeVideoId("not-a-valid-video"))
    }

    @Test
    fun youTubeMusicParserAndBraveEngine_parseSongsBlockAdsCleanUrlsAndVerifyContainers() {
        val sampleYtmJson = JSONObject().put(
            "contents",
            JSONObject().put(
                "tabbedSearchResultsRenderer",
                JSONObject().put(
                    "tabs",
                    JSONArray().put(
                        JSONObject().put(
                            "tabRenderer",
                            JSONObject().put(
                                "content",
                                JSONObject().put(
                                    "sectionListRenderer",
                                    JSONObject().put(
                                        "contents",
                                        JSONArray().put(
                                            JSONObject().put(
                                                "musicShelfRenderer",
                                                JSONObject().put(
                                                    "contents",
                                                    JSONArray().put(
                                                        JSONObject().put(
                                                            "musicResponsiveListItemRenderer",
                                                            JSONObject().apply {
                                                                put(
                                                                    "overlay",
                                                                    JSONObject().put(
                                                                        "musicItemThumbnailOverlayRenderer",
                                                                        JSONObject().put(
                                                                            "content",
                                                                            JSONObject().put(
                                                                                "musicPlayButtonRenderer",
                                                                                JSONObject().put(
                                                                                    "playNavigationEndpoint",
                                                                                    JSONObject().put(
                                                                                        "watchEndpoint",
                                                                                        JSONObject().put("videoId", "1vCPcs2yw8U"),
                                                                                    ),
                                                                                ),
                                                                            ),
                                                                        ),
                                                                    ),
                                                                )
                                                                put(
                                                                    "flexColumns",
                                                                    JSONArray()
                                                                        .put(
                                                                            JSONObject().put(
                                                                                "musicResponsiveListItemFlexColumnRenderer",
                                                                                JSONObject().put(
                                                                                    "text",
                                                                                    JSONObject().put(
                                                                                        "runs",
                                                                                        JSONArray().put(JSONObject().put("text", "Khanya Njalo")),
                                                                                    ),
                                                                                ),
                                                                            ),
                                                                        )
                                                                        .put(
                                                                            JSONObject().put(
                                                                                "musicResponsiveListItemFlexColumnRenderer",
                                                                                JSONObject().put(
                                                                                    "text",
                                                                                    JSONObject().put(
                                                                                        "runs",
                                                                                        JSONArray()
                                                                                            .put(JSONObject().put("text", "Kabza De Small"))
                                                                                            .put(JSONObject().put("text", " • "))
                                                                                            .put(JSONObject().put("text", "8:30")),
                                                                                    ),
                                                                                ),
                                                                            ),
                                                                        ),
                                                                )
                                                                put(
                                                                    "thumbnail",
                                                                    JSONObject().put(
                                                                        "musicThumbnailRenderer",
                                                                        JSONObject().put(
                                                                            "thumbnail",
                                                                            JSONObject().put(
                                                                                "thumbnails",
                                                                                JSONArray().put(JSONObject().put("url", "https://yt3.googleusercontent.com/art.jpg")),
                                                                            ),
                                                                        ),
                                                                    ),
                                                                )
                                                            },
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ).toString()

        val parsedSongs = NqDjStandaloneAi.parseYouTubeMusicSearchJson(sampleYtmJson, limit = 10)
        assertEquals(1, parsedSongs.size)
        assertEquals("yt_1vCPcs2yw8U", parsedSongs[0].id)
        assertEquals("Khanya Njalo", parsedSongs[0].title)
        assertEquals("Kabza De Small", parsedSongs[0].artist)
        assertEquals(510f, parsedSongs[0].durationSec, 0.01f)
        assertEquals("youtube_music", parsedSongs[0].platform)
        assertEquals("https://music.youtube.com/watch?v=1vCPcs2yw8U", parsedSongs[0].url)
        assertEquals("https://yt3.googleusercontent.com/art.jpg", parsedSongs[0].artworkUrl)

        // Brave Ad-Blocker filtering
        assertTrue(YouTubeBraveEngine.isAdOrTrackerUrl("https://googleads.g.doubleclick.net/pagead/viewthroughconversion"))
        assertTrue(YouTubeBraveEngine.isAdOrTrackerUrl("https://www.youtube.com/api/stats/ads?ns=yt"))
        assertTrue(YouTubeBraveEngine.isAdOrTrackerUrl("https://rr1---sn.googlevideo.com/videoplayback?itag=18&oad=1"))
        assertFalse(YouTubeBraveEngine.isAdOrTrackerUrl("https://rr1---sn.googlevideo.com/videoplayback?itag=140&mime=audio%2Fmp4"))

        // VideoPlayback transient param cleaner preserves auth params while dropping range/ump
        val cleaned = YouTubeBraveEngine.cleanVideoPlaybackUrl(
            "https://rr1---sn.googlevideo.com/videoplayback?expire=1700000&itag=140&range=0-65535&rn=2&rbuf=0&ump=1&srfvp=1&sig=ABC",
        )
        assertTrue(cleaned.contains("expire=1700000"))
        assertTrue(cleaned.contains("sig=ABC"))
        assertFalse(cleaned.contains("range="))
        assertFalse(cleaned.contains("ump="))
        assertFalse(cleaned.contains("rn="))

        // Container magic bytes verification rejects HTML/UMP and identifies MP4/WebM/MP3
        val mp4Header = byteArrayOf(0x00, 0x00, 0x00, 0x18, 'f'.code.toByte(), 't'.code.toByte(), 'y'.code.toByte(), 'p'.code.toByte(), 'M'.code.toByte(), '4'.code.toByte(), 'A'.code.toByte(), 0x20)
        assertEquals("m4a", YouTubeBraveEngine.detectAudioExtension(mp4Header))

        val webmHeader = byteArrayOf(0x1A, 0x45, 0xDF.toByte(), 0xA3.toByte(), 0x9F.toByte(), 0x42, 0x86.toByte(), 0x81.toByte(), 0x01, 0x42, 0xF7.toByte(), 0x81.toByte())
        assertEquals("webm", YouTubeBraveEngine.detectAudioExtension(webmHeader))

        val htmlJunk = "<!DOCTYPE html>".toByteArray()
        assertNull(YouTubeBraveEngine.detectAudioExtension(htmlJunk))

        assertEquals("Khanya Njalo", YouTubeBraveEngine.cleanWebPageTitle("Khanya Njalo - YouTube Music"))
    }

    @Test
    fun desktopAutoMixParity_analyzesMixPointsPicksSmartStylesAndTracksPreloads() = runTest {
        // Real waveform with soft intro (0..12%), loud drop (13%..78%), soft outro (79%..100%)
        val peaks = MutableList(100) { idx ->
            when {
                idx < 12 -> 0.18f
                idx < 79 -> 0.85f
                else -> 0.25f
            }
        }
        val (introSec, outroSec) = DjMath.analyzeMixPoints(peaks, durationSec = 200f, bpm = 120f)
        assertTrue("Intro should be in first third, got $introSec", introSec in 4f..60f)
        assertTrue("Outro should be cleanly before EOF, got $outroSec", outroSec in 110f..186f)

        // Smart transition selection matching desktop rules.py
        val tWarm = sampleTrack(1L, bpm = 114f, camelot = "8A", energy = 0.55f)
        val tCompatiblePeak = sampleTrack(2L, bpm = 116f, camelot = "9A", energy = 0.78f)
        val tSlowCooldown = sampleTrack(3L, bpm = 85f, camelot = "4B", energy = 0.35f)
        val tFastSlam = sampleTrack(4L, bpm = 140f, camelot = "2B", energy = 0.90f)

        assertEquals(
            MixStyle.LONG_BLEND,
            DjMath.pickSmartMixStyle(tWarm.copy(energy = 0.70f), tCompatiblePeak, MixStyle.AUTO),
        )
        assertEquals(
            MixStyle.ECHO_OUT,
            DjMath.pickSmartMixStyle(tCompatiblePeak, tSlowCooldown, MixStyle.AUTO),
        )
        assertEquals(
            MixStyle.BRAKE,
            DjMath.pickSmartMixStyle(tWarm, tFastSlam, MixStyle.AUTO),
        )
        assertEquals(
            MixStyle.QUICK_CUT,
            DjMath.pickSmartMixStyle(tWarm, tCompatiblePeak, MixStyle.QUICK_CUT),
        )

        val dispatcher = StandardTestDispatcher(testScheduler)
        val engine = NativeDjEngine(context = null, repository = null, dispatcher = dispatcher)
        try {
            engine.loadTrack(DeckId.A, tWarm, asNextPreload = false)
            engine.loadTrack(DeckId.B, tCompatiblePeak, asNextPreload = true)
            assertFalse(engine.isPreloadedAsNext(DeckId.A))
            assertTrue(engine.isPreloadedAsNext(DeckId.B))
            engine.markPreloadedAsNext(DeckId.B, false)
            assertFalse(engine.isPreloadedAsNext(DeckId.B))
        } finally {
            engine.release()
        }
    }
}
