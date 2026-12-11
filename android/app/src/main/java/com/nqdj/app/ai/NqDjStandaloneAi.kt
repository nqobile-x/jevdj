package com.nqdj.app.ai

import android.content.Context
import com.nqdj.app.BuildConfig
import com.nqdj.app.model.DjCommandResult
import com.nqdj.app.model.StreamResult
import com.nqdj.app.model.Track
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.security.MessageDigest
import kotlin.math.max
import kotlin.math.min

/**
 * Self-contained on-device AI brain, Groq LLM/TTS client, Audius discovery client,
 * and direct YouTube/Piped search & stream resolver so the Android app works anywhere
 * without requiring a laptop/PC backend server.
 */
object NqDjStandaloneAi {

    private const val GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
    private const val GROQ_TTS_URL = "https://api.groq.com/openai/v1/audio/speech"
    private const val GROQ_CHAT_MODEL = "openai/gpt-oss-20b"
    private const val GROQ_CHAT_FALLBACK_MODEL = "llama-3.1-8b-instant"
    private const val GROQ_TTS_MODEL = "canopylabs/orpheus-v1-english"
    private const val GROQ_TTS_VOICE = "troy"

    private const val AUDIUS_API = "https://api.audius.co/v1"
    private val PIPED_MIRRORS = listOf(
        "https://pipedapi.kavin.rocks",
        "https://pipedapi.adminforge.de",
        "https://api.piped.private.coffee",
        "https://pipedapi.tokhmi.xyz",
    )

    private const val DJ_SYSTEM_PROMPT =
        "You are NQ DJ, a Johannesburg club and radio DJ live on the mic between songs. " +
            "You sound like a real human DJ: warm, quick, playful, proud of the Mzansi sound and at home with music from anywhere. " +
            "Say ONE short line, 8 to 18 words, the way an MC or radio DJ speaks between tracks. " +
            "Never mention BPM numbers, Camelot codes, technical stats, hashtags, emojis, or AI clichés."

    data class ParsedLocalCommand(
        val action: String,
        val replyText: String,
        val trackId: Long? = null,
        val vibeApi: String? = null,
        val mixStyleApi: String? = null,
        val volumeDelta: Float? = null,
        val volumeLevel: Float? = null,
        val searchQuery: String? = null,
    )

    fun effectiveGroqKey(overrideKey: String?): String =
        overrideKey?.trim()?.takeIf { it.isNotEmpty() } ?: BuildConfig.GROQ_API_KEY

    fun effectiveJevKey(overrideKey: String?): String =
        overrideKey?.trim()?.takeIf { it.isNotEmpty() } ?: BuildConfig.JEV_API_KEY

    fun hasAiKeys(groqOverride: String? = null, jevOverride: String? = null): Boolean =
        effectiveGroqKey(groqOverride).isNotBlank() || effectiveJevKey(jevOverride).isNotBlank()

    // ---------------------------------------------------------------- Standalone Command Parser

    fun parseCommand(
        rawText: String,
        tracks: List<Track>,
        currentTrack: Track?,
        listenerName: String = "NQ",
    ): ParsedLocalCommand {
        val t = rawText.trim().lowercase()
        val namePrefix = listenerName.trim().takeIf { it.isNotEmpty() }?.let { "$it, " } ?: ""

        if (t.contains("who are you") || t.contains("what are you") || t.contains("your name")) {
            return ParsedLocalCommand("who", "I'm NQ DJ, live in your pocket and ready to spin.")
        }
        if (t.contains("what's playing") || t.contains("what is playing") || t.contains("what song") || t.contains("which song") || t.contains("what track")) {
            return if (currentTrack != null) {
                val by = currentTrack.artist.takeIf { it.isNotBlank() }?.let { " by $it" } ?: ""
                ParsedLocalCommand("now_playing", "Right now that's ${currentTrack.title}$by.")
            } else {
                ParsedLocalCommand("nothing_playing", "Decks are quiet right now — tell me what to load.")
            }
        }
        if (hasAny(t, "auto off", "stop auto", "manual mode", "i'll mix", "let me mix", "take over")) {
            return ParsedLocalCommand("auto_off", "Decks are yours, ${namePrefix.trimEnd(',', ' ')}— manual control.")
        }
        if (hasAny(t, "auto on", "start auto", "auto mode", "take the decks", "you mix", "start the set", "start playing", "play something")) {
            return ParsedLocalCommand("auto_on", "Locking in now — NQ DJ taking over the decks!")
        }
        if (hasAny(t, "smart fade out", "fade out", "outro fade", "slowly stop")) {
            return ParsedLocalCommand("fade_out", "Bringing this one down smooth.")
        }
        if (hasAny(t, "smart fade", "fade in", "fade next", "smooth fade")) {
            return ParsedLocalCommand("smart_fade", "Sliding in the next track on a smart fade.")
        }
        if (hasAny(t, "smart transition", "smart mix", "best transition")) {
            return ParsedLocalCommand("smart_transition", "Smart transition armed — locking pitch and swapping bass.")
        }
        if (hasAny(t, "switch it up", "change the vibe", "switch up", "something different")) {
            return ParsedLocalCommand("switch", "Say less, switching up the energy right now.")
        }
        if (hasAny(t, "smart order", "order the set", "arrange the set", "plan the set", "reoptimize")) {
            return ParsedLocalCommand("smart_order", "Re-arranging your set energy arc now.")
        }
        if (hasAny(t, "mix now", "mix it now", "next song", "next track", "skip", "drop it", "next one")) {
            return ParsedLocalCommand("mix_now", "Mixing into the next joint right on the beat!")
        }
        if (hasAny(t, "louder", "volume up", "turn it up", "crank it", "boost volume")) {
            return ParsedLocalCommand("volume", "Turning the booth up!", volumeDelta = 0.15f)
        }
        if (hasAny(t, "quieter", "softer", "volume down", "turn it down", "lower the volume")) {
            return ParsedLocalCommand("volume", "Bringing the level down a notch.", volumeDelta = -0.15f)
        }
        if (hasAny(t, "pause", "stop the music", "stop playing", "hold on")) {
            return ParsedLocalCommand("pause", "Holding the decks right there.")
        }
        if (t == "play" || t == "resume" || hasAny(t, "carry on", "unpause", "play again")) {
            return ParsedLocalCommand("play", "Back live on the floor!")
        }
        if (hasAny(t, "warm up", "warmup", "chill vibes", "slow it down", "cool down", "afterhours")) {
            val vibeApi = if (t.contains("cool") || t.contains("afterhours")) "cool-down" else "warm-up"
            return ParsedLocalCommand("vibe", "Setting the room to ${vibeApi.replace('-', ' ')} mode.", vibeApi = vibeApi)
        }
        if (hasAny(t, "peak", "turn up", "banger", "go hard", "hype it up", "energy up")) {
            return ParsedLocalCommand("vibe", "Peak time energy! Let's turn the room upside down.", vibeApi = "peak")
        }
        if (hasAny(t, "build", "steady")) {
            return ParsedLocalCommand("vibe", "Building the groove step by step.", vibeApi = "build")
        }

        // Track search in library when user says "play X" / "drop X" / "put on X"
        val cleanQuery = t
            .replace(Regex("^(please\\s+)?(play|drop|load|spin|put on|youtube|search)\\s+"), "")
            .trim()
        if (cleanQuery.length >= 2) {
            val matched = findBestTrackMatch(cleanQuery, tracks)
            if (matched != null) {
                return ParsedLocalCommand(
                    action = "play_track",
                    replyText = "You got it — loading up ${matched.title} right now!",
                    trackId = matched.id,
                )
            }
            if (t.startsWith("youtube ") || t.startsWith("search ") || t.startsWith("play ")) {
                return ParsedLocalCommand(
                    action = "search_stream",
                    replyText = "Searching online streams for $cleanQuery right now.",
                    searchQuery = cleanQuery,
                )
            }
        }

        return ParsedLocalCommand("chat", "")
    }

    private fun hasAny(text: String, vararg phrases: String): Boolean =
        phrases.any { text.contains(it) }

    private fun findBestTrackMatch(query: String, tracks: List<Track>): Track? {
        val tokens = query.split(Regex("\\s+")).filter { it.length >= 2 }
        if (tokens.isEmpty()) return null
        return tracks.maxByOrNull { tr ->
            val hay = "${tr.title} ${tr.artist} ${tr.genre}".lowercase()
            var score = 0
            if (hay.contains(query)) score += 10
            for (tok in tokens) {
                if (hay.contains(tok)) score += 3
            }
            score
        }?.takeIf { tr ->
            val hay = "${tr.title} ${tr.artist} ${tr.genre}".lowercase()
            tokens.any { hay.contains(it) }
        }
    }

    // ---------------------------------------------------------------- Direct Groq LLM + TTS

    suspend fun askGroqReply(
        userPrompt: String,
        currentTrack: Track?,
        nextTrack: Track?,
        listenerName: String,
        groqApiKeyOverride: String? = null,
    ): String = withContext(Dispatchers.IO) {
        val apiKey = effectiveGroqKey(groqApiKeyOverride)
        val context = buildString {
            append("Listener name: $listenerName. ")
            if (currentTrack != null) append("Currently playing: ${currentTrack.artist} - ${currentTrack.title}. ")
            if (nextTrack != null) append("Up next: ${nextTrack.artist} - ${nextTrack.title}. ")
            append("Listener says: \"$userPrompt\". Reply in 8 to 18 words as NQ DJ.")
        }
        if (apiKey.isNotBlank()) {
            callGroqChat(apiKey, DJ_SYSTEM_PROMPT, context)?.let { return@withContext it }
        }
        "Sharp $listenerName — keeping the decks hot and moving right through your crate!"
    }

    suspend fun generateDjLineStandalone(
        currentTrack: Track?,
        nextTrack: Track,
        mode: String,
        listenerName: String,
        groqApiKeyOverride: String? = null,
    ): String = withContext(Dispatchers.IO) {
        val apiKey = effectiveGroqKey(groqApiKeyOverride)
        val trackDesc = listOf(nextTrack.artist, nextTrack.title).filter { it.isNotBlank() }.joinToString(" - ")
        if (apiKey.isNotBlank()) {
            val prompt = when (mode) {
                "intro" -> "Opening track of the set for listener $listenerName: $trackDesc (${nextTrack.genre}). Greet them as NQ DJ and drop the opener."
                "switch" -> "Switching vibe for $listenerName into $trackDesc (${nextTrack.genre}). Own the sudden switch."
                else -> "Transitioning from ${currentTrack?.title ?: "previous track"} into $trackDesc (${nextTrack.genre}) for $listenerName. Hype the handover."
            }
            callGroqChat(apiKey, DJ_SYSTEM_PROMPT, prompt)?.let { return@withContext it }
        }

        val nameTag = listenerName.takeIf { it.isNotBlank() }?.let { ", $it" } ?: ""
        when (mode) {
            "intro" -> "Heita$nameTag! NQ DJ live in the booth, opening up with $trackDesc."
            "switch" -> "Sharp$nameTag — switching the lane smooth into $trackDesc."
            else -> "Yebo$nameTag! Sliding cleanly into $trackDesc, turn it up!"
        }
    }

    suspend fun synthesizeGroqVoiceWav(
        text: String,
        cacheDir: File,
        groqApiKeyOverride: String? = null,
    ): File? = withContext(Dispatchers.IO) {
        val apiKey = effectiveGroqKey(groqApiKeyOverride)
        val clean = text.trim()
        if (apiKey.isBlank() || clean.isEmpty()) return@withContext null

        val digest = MessageDigest.getInstance("SHA-1")
            .digest(clean.toByteArray())
            .joinToString("") { "%02x".format(it) }
            .take(14)
        val outFile = File(cacheDir, "nq_voice_$digest.wav")
        if (outFile.exists() && outFile.length() > 1024L) {
            return@withContext outFile
        }

        var conn: HttpURLConnection? = null
        try {
            val body = JSONObject().apply {
                put("model", GROQ_TTS_MODEL)
                put("input", clean)
                put("voice", GROQ_TTS_VOICE)
                put("response_format", "wav")
            }.toString()

            conn = (URL(GROQ_TTS_URL).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                doOutput = true
                connectTimeout = 8000
                readTimeout = 15000
                setRequestProperty("Authorization", "Bearer $apiKey")
                setRequestProperty("Content-Type", "application/json")
            }
            conn.outputStream.bufferedWriter().use { it.write(body) }
            if (conn.responseCode !in 200..299) return@withContext null

            val tmp = File(cacheDir, "nq_voice_$digest.tmp")
            BufferedInputStream(conn.inputStream).use { input ->
                FileOutputStream(tmp).use { output ->
                    input.copyTo(output)
                }
            }
            if (tmp.length() > 1024L) {
                if (outFile.exists()) outFile.delete()
                if (tmp.renameTo(outFile)) return@withContext outFile
                return@withContext tmp
            }
            tmp.delete()
            null
        } catch (_: Throwable) {
            null
        } finally {
            conn?.disconnect()
        }
    }

    private fun callGroqChat(apiKey: String, systemPrompt: String, userPrompt: String): String? {
        for (model in listOf(GROQ_CHAT_MODEL, GROQ_CHAT_FALLBACK_MODEL)) {
            var conn: HttpURLConnection? = null
            try {
                val payload = JSONObject().apply {
                    put("model", model)
                    put("temperature", 0.85)
                    put("max_tokens", 80)
                    put(
                        "messages",
                        JSONArray().apply {
                            put(JSONObject().apply {
                                put("role", "system")
                                put("content", systemPrompt)
                            })
                            put(JSONObject().apply {
                                put("role", "user")
                                put("content", userPrompt)
                            })
                        },
                    )
                }.toString()

                conn = (URL(GROQ_CHAT_URL).openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    doOutput = true
                    connectTimeout = 7000
                    readTimeout = 10000
                    setRequestProperty("Authorization", "Bearer $apiKey")
                    setRequestProperty("Content-Type", "application/json")
                }
                conn.outputStream.bufferedWriter().use { it.write(payload) }
                if (conn.responseCode !in 200..299) continue
                val resp = conn.inputStream.bufferedReader().use { it.readText() }
                val choices = JSONObject(resp).optJSONArray("choices") ?: continue
                val msg = choices.optJSONObject(0)?.optJSONObject("message")?.optString("content", "")?.trim()
                if (!msg.isNullOrBlank()) {
                    return msg.replace("\"", "").trim()
                }
            } catch (_: Throwable) {
                // try fallback model
            } finally {
                conn?.disconnect()
            }
        }
        return null
    }

    // ---------------------------------------------------------------- Direct Audius Open Music API (No Server Needed)

    suspend fun fetchAudiusTrending(genre: String? = null, limit: Int = 25): List<StreamResult> =
        withContext(Dispatchers.IO) {
            val gParam = genre?.trim()?.takeIf { it.isNotEmpty() && !it.equals("All", true) }
                ?.let { "&genre=${URLEncoder.encode(it, "UTF-8")}" } ?: ""
            val url = "$AUDIUS_API/tracks/trending?app_name=NQDJ&limit=$limit$gParam"
            val body = httpGetText(url, timeoutMs = 10000) ?: return@withContext emptyList()
            parseAudiusTracks(body)
        }

    suspend fun searchAudius(query: String, limit: Int = 25): List<StreamResult> =
        withContext(Dispatchers.IO) {
            val q = query.trim()
            if (q.isEmpty()) return@withContext fetchAudiusTrending(null, limit)
            val encoded = URLEncoder.encode(q, "UTF-8")
            val url = "$AUDIUS_API/tracks/search?query=$encoded&app_name=NQDJ&limit=$limit"
            val body = httpGetText(url, timeoutMs = 10000) ?: return@withContext emptyList()
            parseAudiusTracks(body)
        }

    private fun parseAudiusTracks(rawJson: String): List<StreamResult> {
        return try {
            val data = JSONObject(rawJson).optJSONArray("data") ?: return emptyList()
            val out = ArrayList<StreamResult>(data.length())
            for (i in 0 until data.length()) {
                val obj = data.optJSONObject(i) ?: continue
                val id = obj.optString("id", "").trim()
                if (id.isEmpty()) continue
                if (!obj.optBoolean("is_streamable", true)) continue
                val dur = obj.optDouble("duration", 0.0).toFloat()
                if (dur < 45f || dur > 720f) continue
                val user = obj.optJSONObject("user")
                val artist = user?.optString("name", "")?.ifBlank { "Audius Artist" } ?: "Audius Artist"
                val title = obj.optString("title", "Untitled").ifBlank { "Untitled" }
                val art = obj.optJSONObject("artwork")?.optString("150x150", "")?.ifBlank { null }
                val bpm = if (obj.has("bpm") && !obj.isNull("bpm")) obj.optDouble("bpm", 0.0).toFloat() else 0f
                val key = if (obj.has("musical_key") && !obj.isNull("musical_key")) obj.optString("musical_key", "") else ""
                val streamUrl = "$AUDIUS_API/tracks/$id/stream?app_name=NQDJ"

                val metaArtist = buildString {
                    append(artist)
                    if (bpm > 40f) append(" · ${bpm.toInt()} BPM")
                    if (key.isNotBlank()) append(" · $key")
                }

                out += StreamResult(
                    id = "audius_$id",
                    title = title,
                    artist = metaArtist,
                    durationSec = dur,
                    url = streamUrl,
                    platform = "audius",
                    artworkUrl = art,
                )
            }
            out
        } catch (_: Throwable) {
            emptyList()
        }
    }

    // ---------------------------------------------------------------- Direct Standalone YouTube Music Search & Brave-Style Extraction

    private const val YT_MUSIC_SEARCH_URL = "https://music.youtube.com/youtubei/v1/search?prettyPrint=false"
    private const val YT_MUSIC_SONGS_PARAMS = "EgWKAQIIAWoMEAMQBBAJEAoQBRAV"

    suspend fun searchYouTubeMusicDirect(query: String, limit: Int = 15): List<StreamResult> =
        withContext(Dispatchers.IO) {
            val q = query.trim()
            if (q.isEmpty()) return@withContext emptyList()
            val payload = JSONObject().apply {
                put(
                    "context",
                    JSONObject().put(
                        "client",
                        JSONObject().apply {
                            put("clientName", "WEB_REMIX")
                            put("clientVersion", "1.20241118.01.00")
                        },
                    ),
                )
                put("query", q)
                put("params", YT_MUSIC_SONGS_PARAMS)
            }
            val body = httpPostText(
                urlString = YT_MUSIC_SEARCH_URL,
                jsonPayload = payload.toString(),
                timeoutMs = 9000,
                userAgent = YouTubeBraveEngine.MOBILE_CHROME_UA,
                extraHeaders = mapOf(
                    "Origin" to "https://music.youtube.com",
                    "Referer" to "https://music.youtube.com/",
                ),
            ) ?: return@withContext emptyList()
            parseYouTubeMusicSearchJson(body, limit)
        }

    fun parseYouTubeMusicSearchJson(rawJson: String, limit: Int = 15): List<StreamResult> {
        return try {
            val root = JSONObject(rawJson)
            val tabs = root
                .optJSONObject("contents")
                ?.optJSONObject("tabbedSearchResultsRenderer")
                ?.optJSONArray("tabs") ?: return emptyList()
            val out = ArrayList<StreamResult>(limit)
            val seen = HashSet<String>()

            for (tIdx in 0 until tabs.length()) {
                val sections = tabs.optJSONObject(tIdx)
                    ?.optJSONObject("tabRenderer")
                    ?.optJSONObject("content")
                    ?.optJSONObject("sectionListRenderer")
                    ?.optJSONArray("contents") ?: continue
                for (sIdx in 0 until sections.length()) {
                    val items = sections.optJSONObject(sIdx)
                        ?.optJSONObject("musicShelfRenderer")
                        ?.optJSONArray("contents") ?: continue
                    for (i in 0 until items.length()) {
                        val item = items.optJSONObject(i)
                            ?.optJSONObject("musicResponsiveListItemRenderer") ?: continue
                        val parsed = parseYtMusicListItem(item) ?: continue
                        if (!seen.add(parsed.id)) continue
                        out += parsed
                        if (out.size >= limit) return out
                    }
                }
            }
            out
        } catch (_: Throwable) {
            emptyList()
        }
    }

    private fun parseYtMusicListItem(item: JSONObject): StreamResult? {
        val overlayVid = item.optJSONObject("overlay")
            ?.optJSONObject("musicItemThumbnailOverlayRenderer")
            ?.optJSONObject("content")
            ?.optJSONObject("musicPlayButtonRenderer")
            ?.optJSONObject("playNavigationEndpoint")
            ?.optJSONObject("watchEndpoint")
            ?.optString("videoId", "")
            ?.trim()
            .orEmpty()

        val flexCols = item.optJSONArray("flexColumns") ?: return null
        val col0Runs = flexCols.optJSONObject(0)
            ?.optJSONObject("musicResponsiveListItemFlexColumnRenderer")
            ?.optJSONObject("text")
            ?.optJSONArray("runs")

        var title = ""
        var titleVid = ""
        if (col0Runs != null && col0Runs.length() > 0) {
            val sb = StringBuilder()
            for (r in 0 until col0Runs.length()) {
                val runObj = col0Runs.optJSONObject(r) ?: continue
                sb.append(runObj.optString("text", ""))
                if (titleVid.isEmpty()) {
                    titleVid = runObj.optJSONObject("navigationEndpoint")
                        ?.optJSONObject("watchEndpoint")
                        ?.optString("videoId", "")
                        ?.trim()
                        .orEmpty()
                }
            }
            title = sb.toString().trim()
        }
        val vid = overlayVid.ifEmpty { titleVid }
        if (vid.isEmpty() || title.isEmpty()) return null

        val col1Runs = flexCols.optJSONObject(1)
            ?.optJSONObject("musicResponsiveListItemFlexColumnRenderer")
            ?.optJSONObject("text")
            ?.optJSONArray("runs")

        val artists = StringBuilder()
        var durationSec = 0f
        if (col1Runs != null) {
            var hitSeparator = false
            for (r in 0 until col1Runs.length()) {
                val runObj = col1Runs.optJSONObject(r) ?: continue
                val txt = runObj.optString("text", "")
                val parsedDur = parseDurationText(txt)
                if (parsedDur > 0f) {
                    durationSec = parsedDur
                }
                if (txt.contains("•")) {
                    hitSeparator = true
                    continue
                }
                if (!hitSeparator && txt.isNotBlank()) {
                    artists.append(txt)
                }
            }
        }

        val thumbs = item.optJSONObject("thumbnail")
            ?.optJSONObject("musicThumbnailRenderer")
            ?.optJSONObject("thumbnail")
            ?.optJSONArray("thumbnails")
        val artUrl = if (thumbs != null && thumbs.length() > 0) {
            thumbs.optJSONObject(thumbs.length() - 1)?.optString("url", "")?.ifBlank { null }
        } else null

        val cleanArtist = artists.toString().trim().ifBlank { "YouTube Music" }
        return StreamResult(
            id = "yt_$vid",
            title = title,
            artist = cleanArtist,
            durationSec = durationSec,
            url = "https://music.youtube.com/watch?v=$vid",
            platform = "youtube_music",
            artworkUrl = artUrl,
        )
    }

    private fun parseDurationText(text: String): Float {
        val clean = text.trim()
        if (!Regex("""^\d+(:\d{2}){1,2}$""").matches(clean)) return 0f
        val parts = clean.split(':').mapNotNull { it.toIntOrNull() }
        return when (parts.size) {
            2 -> (parts[0] * 60 + parts[1]).toFloat()
            3 -> (parts[0] * 3600 + parts[1] * 60 + parts[2]).toFloat()
            else -> 0f
        }
    }

    suspend fun searchYouTubeDirect(query: String, limit: Int = 15): List<StreamResult> =
        withContext(Dispatchers.IO) {
            val q = query.trim()
            if (q.isEmpty()) return@withContext emptyList()

            // 1. Direct YouTube Music catalog (WEB_REMIX API - clean songs, artists, durations)
            val ytMusic = searchYouTubeMusicDirect(q, limit)
            if (ytMusic.isNotEmpty()) return@withContext ytMusic

            val encoded = URLEncoder.encode(q, "UTF-8")

            // 2. Fallback: Piped public search API mirrors
            for (base in PIPED_MIRRORS) {
                val body = httpGetText("$base/search?q=$encoded&filter=music_songs", timeoutMs = 6000)
                    ?: httpGetText("$base/search?q=$encoded&filter=videos", timeoutMs = 6000)
                    ?: continue
                val parsed = parsePipedSearch(body, limit)
                if (parsed.isNotEmpty()) return@withContext parsed
            }

            // 3. Fallback: scrape YouTube search page initial JSON directly from phone
            val html = httpGetText(
                "https://www.youtube.com/results?search_query=$encoded",
                timeoutMs = 9000,
                userAgent = "Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 Chrome/126.0 Mobile Safari/537.36",
            )
            if (html != null) {
                val scraped = parseYouTubeHtmlResults(html, limit)
                if (scraped.isNotEmpty()) return@withContext scraped
            }

            emptyList()
        }

    suspend fun resolveYouTubeDirectAudioUrl(
        videoIdOrUrl: String,
        context: Context? = null,
    ): String? = withContext(Dispatchers.IO) {
        if (context != null) {
            YouTubeBraveEngine.resolveAndCacheAudioFile(context, videoIdOrUrl)
                ?.absolutePath
                ?.let { return@withContext it }
        }
        val vid = extractYouTubeVideoId(videoIdOrUrl) ?: return@withContext null
        for (base in PIPED_MIRRORS) {
            val body = httpGetText("$base/streams/$vid", timeoutMs = 6000) ?: continue
            val streamUrl = parsePipedBestAudioUrl(body)
            if (streamUrl != null) return@withContext streamUrl
        }
        null
    }

    private fun httpPostText(
        urlString: String,
        jsonPayload: String,
        timeoutMs: Int = 8000,
        userAgent: String = "NQDJ-Android/1.0",
        extraHeaders: Map<String, String> = emptyMap(),
    ): String? {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                doOutput = true
                connectTimeout = timeoutMs
                readTimeout = timeoutMs
                setRequestProperty("Content-Type", "application/json")
                setRequestProperty("User-Agent", userAgent)
                for ((k, v) in extraHeaders) {
                    setRequestProperty(k, v)
                }
            }
            conn.outputStream.use { it.write(jsonPayload.toByteArray(Charsets.UTF_8)) }
            if (conn.responseCode !in 200..299) return null
            conn.inputStream.bufferedReader().use { it.readText() }
        } catch (_: Throwable) {
            null
        } finally {
            conn?.disconnect()
        }
    }

    fun extractYouTubeVideoId(idOrUrl: String): String? {
        val raw = idOrUrl.trim()
            .removePrefix("yt_")
            .removePrefix("audius_")
        if (Regex("^[A-Za-z0-9_-]{11}$").matches(raw)) return raw
        val match = Regex("(?:v=|youtu\\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})").find(raw)
        return match?.groupValues?.getOrNull(1)
    }

    private fun parsePipedSearch(raw: String, limit: Int): List<StreamResult> {
        return try {
            val items = JSONObject(raw).optJSONArray("items") ?: return emptyList()
            val out = ArrayList<StreamResult>(min(limit, items.length()))
            for (i in 0 until items.length()) {
                val obj = items.optJSONObject(i) ?: continue
                val urlPath = obj.optString("url", "")
                val vid = extractYouTubeVideoId(urlPath) ?: continue
                val title = obj.optString("title", "YouTube Track").ifBlank { "YouTube Track" }
                val uploader = obj.optString("uploaderName", "YouTube").ifBlank { "YouTube" }
                val dur = obj.optDouble("duration", 0.0).toFloat().coerceAtLeast(0f)
                if (dur > 0f && (dur < 30f || dur > 900f)) continue
                out += StreamResult(
                    id = "yt_$vid",
                    title = title,
                    artist = uploader,
                    durationSec = dur,
                    url = "https://www.youtube.com/watch?v=$vid",
                    platform = "youtube",
                    artworkUrl = obj.optString("thumbnail", "").ifBlank { null },
                )
                if (out.size >= limit) break
            }
            out
        } catch (_: Throwable) {
            emptyList()
        }
    }

    private fun parsePipedBestAudioUrl(raw: String): String? {
        return try {
            val streams = JSONObject(raw).optJSONArray("audioStreams") ?: return null
            var bestUrl: String? = null
            var bestScore = -1
            for (i in 0 until streams.length()) {
                val s = streams.optJSONObject(i) ?: continue
                val url = s.optString("url", "").trim()
                if (url.isEmpty()) continue
                val mime = s.optString("mimeType", "").lowercase()
                val bitrate = s.optInt("bitrate", 0)
                // Prefer M4A/MP4 audio for native Android MediaPlayer compatibility
                val codecBonus = if (mime.contains("mp4") || mime.contains("m4a")) 1_000_000 else 0
                val score = codecBonus + bitrate
                if (score > bestScore) {
                    bestScore = score
                    bestUrl = url
                }
            }
            bestUrl
        } catch (_: Throwable) {
            null
        }
    }

    private fun parseYouTubeHtmlResults(html: String, limit: Int): List<StreamResult> {
        val out = ArrayList<StreamResult>(limit)
        val seen = HashSet<String>()
        val regex = Regex("""\"videoId\":\"([A-Za-z0-9_-]{11})\".*?\"title\":\{\"runs\":\[\{\"text\":\"([^"\\]+)\"""")
        for (m in regex.findAll(html)) {
            val vid = m.groupValues[1]
            if (!seen.add(vid)) continue
            val title = m.groupValues[2]
                .replace("\\u0026", "&")
                .replace("\\/", "/")
            out += StreamResult(
                id = "yt_$vid",
                title = title,
                artist = "YouTube",
                durationSec = 200f,
                url = "https://www.youtube.com/watch?v=$vid",
                platform = "youtube",
            )
            if (out.size >= limit) break
        }
        return out
    }

    private fun httpGetText(
        urlString: String,
        timeoutMs: Int = 8000,
        userAgent: String = "NQDJ-Android/1.0",
    ): String? {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = timeoutMs
                readTimeout = timeoutMs
                instanceFollowRedirects = true
                setRequestProperty("User-Agent", userAgent)
                setRequestProperty("Accept", "application/json,text/html")
            }
            if (conn.responseCode !in 200..299) return null
            conn.inputStream.bufferedReader().use { it.readText() }
        } catch (_: Throwable) {
            null
        } finally {
            conn?.disconnect()
        }
    }
}
