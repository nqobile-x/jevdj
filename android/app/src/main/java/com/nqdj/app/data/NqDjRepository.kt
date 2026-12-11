package com.nqdj.app.data

import android.content.ContentUris
import android.content.Context
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri
import android.provider.MediaStore
import com.nqdj.app.model.AiDecision
import com.nqdj.app.model.DjCommandResult
import com.nqdj.app.model.DjMath
import com.nqdj.app.model.MixStyle
import com.nqdj.app.model.NextPick
import com.nqdj.app.model.OrderQueueItem
import com.nqdj.app.model.ServerHealth
import com.nqdj.app.model.StreamResult
import com.nqdj.app.model.Track
import com.nqdj.app.model.Vibe
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.ByteOrder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.random.Random

/**
 * Dual-source library & sync repository:
 * - Scans local device audio via Android MediaStore.Audio.Media
 * - Syncs optionally with NQ DJ FastAPI backend via java.net.HttpURLConnection + org.json
 * - Decodes real waveform peaks via MediaExtractor + MediaCodec with deterministic fallback
 */
class NqDjRepository(
    private val context: Context? = null,
    initialBaseUrl: String = DEFAULT_BASE_URL,
) {
    private val _baseUrl = MutableStateFlow(normalizeBaseUrl(initialBaseUrl))
    val baseUrl: StateFlow<String> = _baseUrl.asStateFlow()

    private val _serverOnline = MutableStateFlow(false)
    val serverOnline: StateFlow<Boolean> = _serverOnline.asStateFlow()

    private val _cachedTracks = MutableStateFlow<List<Track>>(emptyList())
    val cachedTracks: StateFlow<List<Track>> = _cachedTracks.asStateFlow()

    private val _localOrderQueue = MutableStateFlow<List<OrderQueueItem>>(emptyList())

    fun setServerUrl(rawUrl: String) {
        _baseUrl.value = normalizeBaseUrl(rawUrl)
        _serverOnline.value = false
    }

    fun audioUrl(trackId: Long): String = "${_baseUrl.value.trimEnd('/')}/audio/$trackId"

    suspend fun autoDiscoverServer(): ServerHealth? = withContext(Dispatchers.IO) {
        val candidates = listOf(
            _baseUrl.value,
            DEFAULT_BASE_URL,
            "http://192.168.0.249:8000",
            "http://10.0.2.2:8000",
        )
            .map { normalizeBaseUrl(it) }
            .distinct()

        for (candidate in candidates) {
            val body = httpGet("$candidate/health", timeoutMs = 1500) ?: continue
            val health = try {
                parseHealthJson(JSONObject(body))
            } catch (_: Exception) {
                null
            }
            if (health != null && health.ok) {
                _baseUrl.value = candidate
                _serverOnline.value = true
                return@withContext health
            }
        }
        _serverOnline.value = false
        null
    }

    suspend fun checkHealth(): ServerHealth? = withContext(Dispatchers.IO) {
        val body = httpGet("${_baseUrl.value}/health", timeoutMs = 2500)
        if (body == null) {
            _serverOnline.value = false
            return@withContext null
        }
        return@withContext try {
            val health = parseHealthJson(JSONObject(body))
            _serverOnline.value = health.ok
            health
        } catch (_: Exception) {
            _serverOnline.value = false
            null
        }
    }

    /**
     * Fetches the track library from the NQ DJ FastAPI backend if reachable;
     * otherwise falls back cleanly to local MediaStore audio scan.
     */
    suspend fun fetchLibrary(includeLocalFallback: Boolean = true): List<Track> = withContext(Dispatchers.IO) {
        val remoteBody = httpGet("${_baseUrl.value}/library", timeoutMs = 15000)
        if (remoteBody != null) {
            try {
                val arr = JSONArray(remoteBody)
                val remoteTracks = parseTracksJson(arr, _baseUrl.value)
                _serverOnline.value = true
                if (remoteTracks.isNotEmpty() || !includeLocalFallback) {
                    _cachedTracks.value = remoteTracks
                    return@withContext remoteTracks
                }
            } catch (_: Exception) {
                _serverOnline.value = false
            }
        } else {
            _serverOnline.value = false
        }

        if (!includeLocalFallback) {
            return@withContext _cachedTracks.value
        }

        val local = scanLocalAudio()
        if (local.isNotEmpty()) {
            _cachedTracks.value = local
            return@withContext local
        }
        _cachedTracks.value
    }

    /**
     * Scans device local audio via Android MediaStore.Audio.Media.
     * Assigns deterministic BPM/Camelot/energy/intro/outro/peaks preview metadata
     * and content:// URIs for native playback.
     */
    suspend fun scanLocalAudio(): List<Track> = withContext(Dispatchers.IO) {
        val resolver = context?.contentResolver ?: return@withContext emptyList()
        val collection = MediaStore.Audio.Media.EXTERNAL_CONTENT_URI
        val projection = arrayOf(
            MediaStore.Audio.Media._ID,
            MediaStore.Audio.Media.TITLE,
            MediaStore.Audio.Media.ARTIST,
            MediaStore.Audio.Media.DURATION,
            MediaStore.Audio.Media.DISPLAY_NAME,
            MediaStore.Audio.Media.IS_MUSIC,
        )
        val selection = "${MediaStore.Audio.Media.IS_MUSIC} != 0 AND ${MediaStore.Audio.Media.DURATION} >= 15000"
        val sortOrder = "${MediaStore.Audio.Media.TITLE} ASC"
        val tracks = mutableListOf<Track>()

        try {
            resolver.query(collection, projection, selection, null, sortOrder)?.use { cursor ->
                val idCol = cursor.getColumnIndexOrThrow(MediaStore.Audio.Media._ID)
                val titleCol = cursor.getColumnIndexOrThrow(MediaStore.Audio.Media.TITLE)
                val artistCol = cursor.getColumnIndexOrThrow(MediaStore.Audio.Media.ARTIST)
                val durCol = cursor.getColumnIndexOrThrow(MediaStore.Audio.Media.DURATION)
                val nameCol = cursor.getColumnIndexOrThrow(MediaStore.Audio.Media.DISPLAY_NAME)

                while (cursor.moveToNext()) {
                    val mediaId = cursor.getLong(idCol)
                    val rawTitle = cursor.getString(titleCol).orEmpty().trim()
                    val rawArtist = cursor.getString(artistCol).orEmpty().trim()
                    val displayName = cursor.getString(nameCol).orEmpty().substringBeforeLast('.')
                    val durationMs = cursor.getLong(durCol)
                    val durationSec = (durationMs / 1000f).coerceAtLeast(15f)
                    val contentUri = ContentUris.withAppendedId(collection, mediaId).toString()

                    val (artist, title) = resolveArtistTitle(rawArtist, rawTitle, displayName)
                    val seed = mediaId * 31L + title.hashCode().toLong()
                    val rng = Random(seed)

                    val bpm = 98f + rng.nextInt(33) // 98..130 BPM
                    val camelotNum = 1 + rng.nextInt(12)
                    val camelotLetter = if (rng.nextBoolean()) 'A' else 'B'
                    val camelot = "$camelotNum$camelotLetter"
                    val energy = (0.34f + rng.nextFloat() * 0.56f).coerceIn(0.2f, 0.95f)
                    val genre = inferGenreFromBpm(bpm, energy)
                    val beatPeriod = 60f / bpm
                    val barSec = 4f * beatPeriod
                    val introEndSec = min(durationSec * 0.28f, max(barSec * 4f, barSec * 8f))
                    val outroStartSec = max(introEndSec + barSec * 4f, durationSec - min(durationSec * 0.22f, barSec * 12f))
                    val loudnessDb = -16.5f + rng.nextFloat() * 6.5f
                    val peaks = generateProceduralPeaks(seed, durationSec, energy, bucketCount = 240)
                    val hotCues = listOf(
                        0f,
                        introEndSec,
                        (durationSec * 0.52f).coerceIn(introEndSec, outroStartSec),
                        outroStartSec,
                    )

                    tracks += Track(
                        id = mediaId,
                        title = title,
                        artist = artist,
                        genre = genre,
                        bpm = bpm,
                        camelot = camelot,
                        energy = energy,
                        durationSec = durationSec,
                        introEndSec = introEndSec,
                        outroStartSec = outroStartSec,
                        loudnessDb = loudnessDb,
                        hotCues = hotCues,
                        uri = contentUri,
                        source = "local",
                        peaks = peaks,
                    )
                }
            }
        } catch (_: Exception) {
            return@withContext emptyList()
        }

        if (tracks.isNotEmpty()) {
            _cachedTracks.value = tracks
        }
        tracks
    }

    suspend fun fetchNextTrack(
        currentId: Long?,
        history: List<Long>,
        vibe: Vibe,
        exclude: List<Long> = emptyList(),
    ): NextPick? = withContext(Dispatchers.IO) {
        val payload = JSONObject().apply {
            if (currentId != null) put("current_id", currentId) else put("current_id", JSONObject.NULL)
            put("history", JSONArray(history))
            put("vibe", vibe.apiName)
            put("exclude", JSONArray(exclude))
        }
        val body = httpPost("${_baseUrl.value}/brain/next", payload.toString(), timeoutMs = 4000)
        if (body != null) {
            try {
                val obj = JSONObject(body)
                val trackObj = obj.getJSONObject("track")
                _serverOnline.value = true
                return@withContext NextPick(
                    trackId = trackObj.getLong("id"),
                    source = obj.optString("source", "jev"),
                    confidence = if (obj.isNull("confidence")) null else obj.optDouble("confidence").toFloat(),
                    reason = obj.optString("reason", "AI DJ pick"),
                    phase = obj.optString("phase", vibe.apiName),
                )
            } catch (_: Exception) {
                // Fall through to local harmonic pick
            }
        }
        pickLocalNextTrack(currentId, history + exclude, vibe)
    }

    suspend fun fetchOrderQueue(): List<OrderQueueItem> = withContext(Dispatchers.IO) {
        val body = httpGet("${_baseUrl.value}/set/order", timeoutMs = 3000)
        if (body != null) {
            try {
                val items = parseOrderQueueJson(JSONObject(body))
                _serverOnline.value = true
                if (items.isNotEmpty()) {
                    _localOrderQueue.value = items
                    return@withContext items
                }
            } catch (_: Exception) {
                // Fall through to local order queue
            }
        }
        if (_localOrderQueue.value.isNotEmpty()) {
            return@withContext _localOrderQueue.value
        }
        val built = buildLocalOrderQueue(_cachedTracks.value)
        _localOrderQueue.value = built
        built
    }

    suspend fun updateOrderQueue(ids: List<Long>): List<OrderQueueItem> = withContext(Dispatchers.IO) {
        val payload = JSONObject().apply { put("ids", JSONArray(ids)) }
        val body = httpPost("${_baseUrl.value}/set/order/queue", payload.toString(), timeoutMs = 3000)
        if (body != null) {
            try {
                val items = parseOrderQueueJson(JSONObject(body))
                _serverOnline.value = true
                _localOrderQueue.value = items
                return@withContext items
            } catch (_: Exception) {
                // Fall through to local update
            }
        }
        val byId = _cachedTracks.value.associateBy { it.id }
        val existingById = _localOrderQueue.value.associateBy { it.trackId }
        val updated = ids.mapIndexed { idx, id ->
            val t = byId[id]
            val prev = existingById[id]
            OrderQueueItem(
                trackId = id,
                pos = idx,
                energy = t?.energy ?: prev?.energy ?: 0.5f,
                played = prev?.played ?: false,
            )
        }
        _localOrderQueue.value = updated
        updated
    }

    suspend fun saveHotCues(trackId: Long, hotCues: List<Float?>): Boolean = withContext(Dispatchers.IO) {
        // Always update local cache immediately
        _cachedTracks.value = _cachedTracks.value.map { t ->
            if (t.id == trackId) t.copy(hotCues = hotCues) else t
        }
        val cuesArr = JSONArray().apply {
            hotCues.take(4).forEach { cue ->
                if (cue == null) put(JSONObject.NULL) else put(cue.toDouble())
            }
        }
        val payload = JSONObject().apply { put("hot_cues", cuesArr) }
        val body = httpPost("${_baseUrl.value}/library/$trackId/cues", payload.toString(), timeoutMs = 3000)
        body != null
    }

    suspend fun fetchAudioBytes(trackId: Long): ByteArray? = withContext(Dispatchers.IO) {
        var conn: HttpURLConnection? = null
        try {
            val url = URL(audioUrl(trackId))
            conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 4000
                readTimeout = 15000
            }
            if (conn.responseCode !in 200..299) return@withContext null
            BufferedInputStream(conn.inputStream).use { input ->
                val out = ByteArrayOutputStream()
                val buf = ByteArray(16 * 1024)
                while (true) {
                    val n = input.read(buf)
                    if (n <= 0) break
                    out.write(buf, 0, n)
                }
                out.toByteArray()
            }
        } catch (_: Exception) {
            null
        } finally {
            conn?.disconnect()
        }
    }

    suspend fun fetchDecisions(limit: Int = 40): List<AiDecision> = withContext(Dispatchers.IO) {
        val body = httpGet("${_baseUrl.value}/decisions?limit=$limit", timeoutMs = 3000)
            ?: return@withContext emptyList()
        return@withContext try {
            parseDecisionsJson(JSONArray(body))
        } catch (_: Exception) {
            emptyList()
        }
    }

    suspend fun searchStreams(query: String): List<StreamResult> = withContext(Dispatchers.IO) {
        val trimmed = query.trim()
        if (trimmed.isEmpty()) return@withContext emptyList()
        if (trimmed.startsWith("http://", ignoreCase = true) || trimmed.startsWith("https://", ignoreCase = true)) {
            return@withContext listOf(
                StreamResult(
                    id = "url_${trimmed.hashCode()}",
                    title = trimmed,
                    artist = if (trimmed.contains("tiktok", ignoreCase = true)) "TikTok URL" else "YouTube URL",
                    durationSec = 0f,
                    url = trimmed,
                    platform = if (trimmed.contains("tiktok", ignoreCase = true)) "tiktok" else "youtube",
                )
            )
        }
        val encoded = URLEncoder.encode(trimmed, Charsets.UTF_8.name())
        val body = httpGet("${_baseUrl.value}/sources/stream/search?q=$encoded&limit=15", timeoutMs = 30000)
            ?: return@withContext emptyList()
        return@withContext try {
            val results = parseStreamResultsJson(JSONArray(body))
            _serverOnline.value = true
            results
        } catch (_: Exception) {
            emptyList()
        }
    }

    suspend fun addStreamTrack(id: String, url: String? = null): Track? = withContext(Dispatchers.IO) {
        val cleanId = if (id.startsWith("url_")) "" else id
        val payload = JSONObject().apply {
            put("id", cleanId)
            if (!url.isNullOrBlank()) put("url", url)
        }
        val postBody = httpPost("${_baseUrl.value}/sources/stream/add", payload.toString(), timeoutMs = 25000)
            ?: return@withContext null

        val postObj = try {
            JSONObject(postBody)
        } catch (_: Exception) {
            return@withContext null
        }

        val resolvedStreamId = postObj.optString("id", id).ifBlank { id }
        val knownTrackId = if (postObj.has("track_id") && !postObj.isNull("track_id")) {
            postObj.optLong("track_id", -1L).takeIf { it > 0L }
        } else {
            null
        }

        val deadlineMs = System.currentTimeMillis() + 60_000L
        while (true) {
            val libBody = httpGet("${_baseUrl.value}/library", timeoutMs = 12000)
            if (libBody != null) {
                try {
                    val arr = JSONArray(libBody)
                    val parsed = parseTracksJson(arr, _baseUrl.value)
                    _serverOnline.value = true
                    _cachedTracks.value = parsed

                    val matchedId = findMatchingLibraryTrackId(
                        arr = arr,
                        knownTrackId = knownTrackId,
                        streamId = resolvedStreamId,
                        streamUrl = url,
                    )
                    val matched = if (matchedId != null) {
                        parsed.firstOrNull { it.id == matchedId }
                    } else {
                        null
                    }
                    if (matched != null) {
                        return@withContext matched.copy(uri = audioUrl(matched.id))
                    }
                } catch (_: Exception) {
                    // Continue polling if transient parse error
                }
            }
            if (System.currentTimeMillis() >= deadlineMs) break
            delay(1200L)
        }
        null
    }

    suspend fun startRadioStation(query: String?, source: String = "stream"): Boolean = withContext(Dispatchers.IO) {
        val payload = JSONObject().apply {
            if (!query.isNullOrBlank()) put("query", query.trim()) else put("query", JSONObject.NULL)
            put("source", source)
        }
        val body = httpPost("${_baseUrl.value}/radio/start", payload.toString(), timeoutMs = 12000)
        if (body != null) {
            _serverOnline.value = true
            true
        } else {
            false
        }
    }

    suspend fun sendDjCommand(text: String, currentTrackId: Long?): DjCommandResult? = withContext(Dispatchers.IO) {
        val payload = JSONObject().apply {
            put("text", text)
            if (currentTrackId != null) put("current_id", currentTrackId) else put("current_id", JSONObject.NULL)
            put("speak", true)
        }
        val body = httpPost("${_baseUrl.value}/voice/command", payload.toString(), timeoutMs = 15000)
            ?: return@withContext null
        return@withContext try {
            val result = parseDjCommandResultJson(JSONObject(body), _baseUrl.value)
            _serverOnline.value = true
            result
        } catch (_: Exception) {
            null
        }
    }

    suspend fun fetchVoiceLine(
        currentTrackId: Long?,
        nextTrackId: Long,
        mode: String = "next",
    ): DjCommandResult? = withContext(Dispatchers.IO) {
        val payload = JSONObject().apply {
            if (currentTrackId != null) put("current_id", currentTrackId) else put("current_id", JSONObject.NULL)
            put("next_id", nextTrackId)
            put("mode", mode)
        }
        val body = httpPost("${_baseUrl.value}/voice/line", payload.toString(), timeoutMs = 15000)
            ?: return@withContext null
        return@withContext try {
            val obj = JSONObject(body)
            val text = obj.optString("text", "").trim()
            val rawAudio = if (obj.has("audio_url") && !obj.isNull("audio_url")) obj.optString("audio_url", "").trim() else ""
            val cleanBase = _baseUrl.value.trimEnd('/')
            val audioUrl = when {
                rawAudio.isEmpty() -> null
                rawAudio.startsWith("http://", true) || rawAudio.startsWith("https://", true) -> rawAudio
                rawAudio.startsWith("/") -> "$cleanBase$rawAudio"
                else -> "$cleanBase/$rawAudio"
            }
            _serverOnline.value = true
            DjCommandResult(ok = true, reply = text, action = mode, voiceAudioUrl = audioUrl, trackId = nextTrackId)
        } catch (_: Exception) {
            null
        }
    }

    suspend fun downloadToCache(
        urlString: String,
        targetFile: File,
        timeoutMs: Int = 25000,
    ): File? = withContext(Dispatchers.IO) {
        if (targetFile.exists() && targetFile.length() > 4096L) {
            return@withContext targetFile
        }
        var conn: HttpURLConnection? = null
        val tmpFile = File(targetFile.parentFile, "${targetFile.name}.tmp")
        try {
            conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 8000
                readTimeout = timeoutMs
            }
            if (conn.responseCode !in 200..299) return@withContext null
            BufferedInputStream(conn.inputStream).use { input ->
                FileOutputStream(tmpFile).use { output ->
                    val buf = ByteArray(16384)
                    while (true) {
                        val read = input.read(buf)
                        if (read <= 0) break
                        output.write(buf, 0, read)
                    }
                }
            }
            if (tmpFile.length() <= 1024L) {
                tmpFile.delete()
                return@withContext null
            }
            if (targetFile.exists()) targetFile.delete()
            if (tmpFile.renameTo(targetFile)) targetFile else tmpFile
        } catch (_: Throwable) {
            runCatching { tmpFile.delete() }
            null
        } finally {
            conn?.disconnect()
        }
    }

    private fun findMatchingLibraryTrackId(
        arr: JSONArray,
        knownTrackId: Long?,
        streamId: String,
        streamUrl: String?,
    ): Long? {
        for (i in 0 until arr.length()) {
            val obj = arr.optJSONObject(i) ?: continue
            val objId = obj.optLong("id", -1L)
            if (objId <= 0L) continue
            if (knownTrackId != null && objId == knownTrackId) return objId
            val sourceId = if (obj.isNull("source_id")) "" else obj.optString("source_id", "")
            if (streamId.isNotBlank() && sourceId == streamId) return objId
            val permalink = if (obj.isNull("permalink")) "" else obj.optString("permalink", "")
            if (!streamUrl.isNullOrBlank() && permalink == streamUrl) return objId
        }
        return null
    }

    /**
     * Extracts normalized waveform peaks (0f..1f) from a local audio URI using
     * MediaExtractor + MediaCodec sampled PCM decoding. Falls back cleanly to a
     * deterministic procedural envelope when codec/file is unavailable (e.g. JVM tests or remote stream).
     */
    suspend fun decodeWaveformPeaks(
        track: Track,
        bucketCount: Int = 240,
    ): List<Float> = withContext(Dispatchers.IO) {
        val uriStr = track.uri
        if (!uriStr.isNullOrBlank() && (uriStr.startsWith("content://") || uriStr.startsWith("file://") || uriStr.startsWith("/"))) {
            val decoded = decodeSampledPeaksWithCodec(uriStr, bucketCount)
            if (decoded != null && decoded.isNotEmpty()) {
                return@withContext decoded
            }
        }
        if (track.peaks.isNotEmpty()) return@withContext track.peaks
        generateProceduralPeaks(track.id, track.durationSec, track.energy, bucketCount)
    }

    private fun decodeSampledPeaksWithCodec(uriStr: String, bucketCount: Int): List<Float>? {
        val extractor = MediaExtractor()
        var codec: MediaCodec? = null
        try {
            if (uriStr.startsWith("content://") || uriStr.startsWith("file://")) {
                val ctx = context ?: return null
                extractor.setDataSource(ctx, Uri.parse(uriStr), null)
            } else {
                extractor.setDataSource(uriStr)
            }

            var audioTrackIndex = -1
            var audioFormat: MediaFormat? = null
            for (i in 0 until extractor.trackCount) {
                val fmt = extractor.getTrackFormat(i)
                val mime = fmt.getString(MediaFormat.KEY_MIME) ?: continue
                if (mime.startsWith("audio/")) {
                    audioTrackIndex = i
                    audioFormat = fmt
                    break
                }
            }
            if (audioTrackIndex < 0 || audioFormat == null) return null

            val mime = audioFormat.getString(MediaFormat.KEY_MIME) ?: return null
            val durationUs = if (audioFormat.containsKey(MediaFormat.KEY_DURATION)) {
                audioFormat.getLong(MediaFormat.KEY_DURATION)
            } else {
                0L
            }
            if (durationUs <= 0L) return null

            extractor.selectTrack(audioTrackIndex)
            codec = MediaCodec.createDecoderByType(mime).apply {
                configure(audioFormat, null, null, 0)
                start()
            }

            val sampleWindows = min(bucketCount, 96)
            val windowPeaks = FloatArray(sampleWindows)
            val info = MediaCodec.BufferInfo()

            for (w in 0 until sampleWindows) {
                val targetUs = (durationUs * w) / sampleWindows
                extractor.seekTo(targetUs, MediaExtractor.SEEK_TO_CLOSEST_SYNC)
                codec.flush()

                var localPeak = 0f
                var decodedFrames = 0
                var attempts = 0
                while (decodedFrames < 2 && attempts < 10) {
                    attempts++
                    val inIdx = codec.dequeueInputBuffer(4000L)
                    if (inIdx >= 0) {
                        val inBuf = codec.getInputBuffer(inIdx)
                        if (inBuf != null) {
                            val size = extractor.readSampleData(inBuf, 0)
                            if (size < 0) {
                                codec.queueInputBuffer(inIdx, 0, 0, 0L, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                            } else {
                                codec.queueInputBuffer(inIdx, 0, size, extractor.sampleTime, 0)
                                extractor.advance()
                            }
                        }
                    }

                    val outIdx = codec.dequeueOutputBuffer(info, 4000L)
                    if (outIdx >= 0) {
                        val outBuf = codec.getOutputBuffer(outIdx)
                        if (outBuf != null && info.size > 0) {
                            outBuf.position(info.offset)
                            outBuf.limit(info.offset + info.size)
                            val shortBuf = outBuf.order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
                            while (shortBuf.hasRemaining()) {
                                val sample = abs(shortBuf.get().toInt()) / 32768f
                                if (sample > localPeak) localPeak = sample
                            }
                            decodedFrames++
                        }
                        codec.releaseOutputBuffer(outIdx, false)
                    } else if (outIdx == MediaCodec.INFO_TRY_AGAIN_LATER) {
                        continue
                    }
                }
                windowPeaks[w] = localPeak.coerceIn(0.05f, 1f)
            }

            val maxVal = windowPeaks.maxOrNull()?.takeIf { it > 0.05f } ?: 1f
            return List(bucketCount) { i ->
                val mapped = (i.toFloat() / max(1, bucketCount - 1)) * (sampleWindows - 1)
                val lo = mapped.toInt().coerceIn(0, sampleWindows - 1)
                val hi = min(sampleWindows - 1, lo + 1)
                val frac = mapped - lo
                val interp = windowPeaks[lo] * (1f - frac) + windowPeaks[hi] * frac
                (interp / maxVal).coerceIn(0.04f, 1f)
            }
        } catch (_: Throwable) {
            return null
        } finally {
            try {
                codec?.stop()
            } catch (_: Throwable) {
            }
            try {
                codec?.release()
            } catch (_: Throwable) {
            }
            try {
                extractor.release()
            } catch (_: Throwable) {
            }
        }
    }

    private fun pickLocalNextTrack(
        currentId: Long?,
        excluded: List<Long>,
        vibe: Vibe,
    ): NextPick? {
        val tracks = _cachedTracks.value
        if (tracks.isEmpty()) return null
        val excl = excluded.toSet()
        val current = tracks.firstOrNull { it.id == currentId }
        val candidates = tracks.filter { it.id != currentId && it.id !in excl }.ifEmpty {
            tracks.filter { it.id != currentId }
        }.ifEmpty { tracks }

        val targetEnergy = when (vibe) {
            Vibe.WARM_UP -> 0.42f
            Vibe.BUILD -> 0.65f
            Vibe.PEAK -> 0.85f
            Vibe.COOL_DOWN -> 0.45f
            Vibe.AUTO -> current?.energy?.plus(0.05f)?.coerceIn(0.35f, 0.88f) ?: 0.62f
        }

        val best = candidates.maxByOrNull { cand ->
            val keyScore = if (current != null) {
                1f - (DjMath.camelotDistance(current.camelot, cand.camelot).coerceAtMost(6) / 6f)
            } else 0.5f
            val bpmScore = if (current != null) {
                (1f - DjMath.bpmDeltaRatio(cand.bpm, current.bpm) * 5f).coerceIn(0f, 1f)
            } else 0.5f
            val energyScore = 1f - abs(cand.energy - targetEnergy)
            keyScore * 0.45f + bpmScore * 0.35f + energyScore * 0.20f
        } ?: return null

        val reason = if (current != null) {
            "Offline harmonic match (${current.camelot}->${best.camelot}, ${best.bpm.toInt()} BPM)"
        } else {
            "Offline crate opener (${best.camelot}, ${best.bpm.toInt()} BPM)"
        }
        return NextPick(
            trackId = best.id,
            source = "rules",
            confidence = 0.78f,
            reason = reason,
            phase = vibe.apiName,
        )
    }

    private fun buildLocalOrderQueue(tracks: List<Track>): List<OrderQueueItem> {
        if (tracks.isEmpty()) return emptyList()
        val remaining = tracks.toMutableList()
        val ordered = mutableListOf<Track>()
        var current = remaining.minByOrNull { it.energy } ?: return emptyList()
        remaining.remove(current)
        ordered += current

        while (remaining.isNotEmpty()) {
            val next = remaining.minByOrNull { cand ->
                val keyCost = DjMath.camelotDistance(current.camelot, cand.camelot) * 0.4f
                val bpmCost = DjMath.bpmDeltaRatio(cand.bpm, current.bpm) * 8f
                val energyJump = abs(cand.energy - current.energy) * 1.5f
                keyCost + bpmCost + energyJump
            } ?: break
            remaining.remove(next)
            ordered += next
            current = next
        }

        return ordered.mapIndexed { idx, t ->
            OrderQueueItem(trackId = t.id, pos = idx, energy = t.energy, played = false)
        }
    }

    private fun httpGet(urlString: String, timeoutMs: Int = 3000): String? {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = timeoutMs
                readTimeout = timeoutMs
                setRequestProperty("Accept", "application/json")
            }
            if (conn.responseCode !in 200..299) return null
            conn.inputStream.bufferedReader().use { it.readText() }
        } catch (_: Exception) {
            null
        } finally {
            conn?.disconnect()
        }
    }

    private fun httpPost(urlString: String, jsonBody: String, timeoutMs: Int = 3000): String? {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                doOutput = true
                connectTimeout = timeoutMs
                readTimeout = timeoutMs
                setRequestProperty("Content-Type", "application/json")
                setRequestProperty("Accept", "application/json")
            }
            conn.outputStream.bufferedWriter().use { it.write(jsonBody) }
            if (conn.responseCode !in 200..299) return null
            conn.inputStream.bufferedReader().use { it.readText() }
        } catch (_: Exception) {
            null
        } finally {
            conn?.disconnect()
        }
    }

    companion object {
        const val DEFAULT_BASE_URL = "http://127.0.0.1:8000"

        fun normalizeBaseUrl(rawUrl: String): String {
            var clean = rawUrl.trim().trimEnd('/')
            if (clean.isEmpty()) return DEFAULT_BASE_URL
            if (!clean.startsWith("http://", ignoreCase = true) &&
                !clean.startsWith("https://", ignoreCase = true)
            ) {
                clean = "http://$clean"
            }
            return clean
        }

        fun generateProceduralPeaks(
            seed: Long,
            durationSec: Float,
            energy: Float,
            bucketCount: Int = 240,
        ): List<Float> {
            val count = max(16, bucketCount)
            val rng = Random(seed)
            val baseLevel = energy.coerceIn(0.25f, 0.92f)
            val phaseOffset = rng.nextFloat() * 6.28f
            return List(count) { i ->
                val pos = i.toFloat() / max(1, count - 1)
                val envelope = when {
                    pos < 0.12f -> 0.35f + (pos / 0.12f) * 0.45f
                    pos > 0.86f -> 0.35f + ((1f - pos) / 0.14f) * 0.5f
                    pos in 0.42f..0.52f -> 0.55f + 0.15f * sin(pos * 18f)
                    else -> 0.78f + 0.18f * sin(pos * 14f + phaseOffset)
                }
                val beatPulse = 0.82f + 0.18f * abs(sin(i * 0.85f + phaseOffset))
                val jitter = 0.84f + rng.nextFloat() * 0.28f
                (baseLevel * envelope * beatPulse * jitter).coerceIn(0.06f, 1.0f)
            }
        }

        fun peaksFromPcm16(pcm: ShortArray, bucketCount: Int = 240): List<Float> {
            if (pcm.isEmpty() || bucketCount <= 0) return emptyList()
            val buckets = min(bucketCount, pcm.size)
            val step = max(1, pcm.size / buckets)
            val raw = FloatArray(buckets)
            var globalMax = 0f
            for (b in 0 until buckets) {
                val start = b * step
                val end = min(pcm.size, start + step)
                var peak = 0f
                for (i in start until end) {
                    val v = abs(pcm[i].toInt()) / 32768f
                    if (v > peak) peak = v
                }
                raw[b] = peak
                if (peak > globalMax) globalMax = peak
            }
            val norm = if (globalMax > 1e-4f) globalMax else 1f
            return List(buckets) { i -> (raw[i] / norm).coerceIn(0f, 1f) }
        }

        fun parseTracksJson(arr: JSONArray, baseUrl: String): List<Track> {
            val cleanBase = baseUrl.trimEnd('/')
            val out = ArrayList<Track>(arr.length())
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val id = obj.optLong("id", i.toLong() + 1L)
                val dur = obj.optDouble("duration", 180.0).toFloat().coerceAtLeast(1f)
                val bpm = obj.optDouble("bpm", 120.0).toFloat().coerceAtLeast(40f)
                val energy = obj.optDouble("energy", 0.6).toFloat().coerceIn(0f, 1f)
                val introEnd = obj.optDouble("intro_end", min(16.0, dur * 0.2)).toFloat()
                val outroStart = obj.optDouble("outro_start", max(introEnd + 8f, dur * 0.82f).toDouble()).toFloat()
                val loudness = if (obj.isNull("loudness_db")) null else obj.optDouble("loudness_db").toFloat()
                val source = if (obj.isNull("source")) "backend" else obj.optString("source", "backend")

                val cuesArr = obj.optJSONArray("hot_cues")
                val hotCues = MutableList<Float?>(4) { null }
                if (cuesArr != null) {
                    for (c in 0 until min(4, cuesArr.length())) {
                        hotCues[c] = if (cuesArr.isNull(c)) null else cuesArr.optDouble(c).toFloat()
                    }
                } else {
                    hotCues[0] = obj.optDouble("first_downbeat", 0.0).toFloat()
                    hotCues[1] = introEnd
                    hotCues[3] = outroStart
                }

                val energyBars = obj.optJSONArray("energy_bars")
                val peaks = if (energyBars != null && energyBars.length() > 0) {
                    expandBarsToPeaks(energyBars, id, energy, 240)
                } else {
                    generateProceduralPeaks(id, dur, energy, 240)
                }

                out += Track(
                    id = id,
                    title = obj.optString("title", "Track $id"),
                    artist = obj.optString("artist", "Unknown Artist"),
                    genre = obj.optString("genre", "Electronic"),
                    bpm = bpm,
                    camelot = obj.optString("camelot", "8A").ifBlank { "8A" },
                    energy = energy,
                    durationSec = dur,
                    introEndSec = introEnd,
                    outroStartSec = outroStart,
                    loudnessDb = loudness,
                    hotCues = hotCues,
                    uri = "$cleanBase/audio/$id",
                    source = source,
                    peaks = peaks,
                )
            }
            return out
        }

        fun parseOrderQueueJson(obj: JSONObject): List<OrderQueueItem> {
            val items = obj.optJSONArray("items") ?: return emptyList()
            val out = ArrayList<OrderQueueItem>(items.length())
            for (i in 0 until items.length()) {
                val row = items.optJSONObject(i) ?: continue
                out += OrderQueueItem(
                    trackId = row.optLong("id", row.optLong("track_id", 0L)),
                    pos = row.optInt("pos", i),
                    energy = row.optDouble("energy", 0.5).toFloat(),
                    played = row.optBoolean("played", false),
                )
            }
            return out
        }

        fun parseDecisionsJson(arr: JSONArray): List<AiDecision> {
            val fmt = SimpleDateFormat("HH:mm:ss", Locale.US)
            val out = ArrayList<AiDecision>(arr.length())
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val rawTs = obj.opt("ts")
                val tsStr = when (rawTs) {
                    is Number -> fmt.format(Date((rawTs.toDouble() * 1000.0).toLong()))
                    is String -> rawTs
                    else -> ""
                }
                val rawAns = obj.opt("answer")
                val ansStr = when (rawAns) {
                    null, JSONObject.NULL -> ""
                    is JSONObject -> rawAns.optString("style", rawAns.toString())
                    else -> rawAns.toString()
                }
                out += AiDecision(
                    id = obj.optLong("id", i.toLong()),
                    kind = obj.optString("kind", "decision"),
                    answer = ansStr,
                    reason = obj.optString("reason", ""),
                    ts = tsStr,
                )
            }
            return out
        }

        fun parseHealthJson(obj: JSONObject): ServerHealth {
            return ServerHealth(
                ok = obj.optBoolean("ok", false),
                jevOnline = obj.optBoolean("jev_online", false),
                tracks = obj.optInt("tracks", 0),
                phase = obj.optString("phase", "warm-up"),
                vibe = Vibe.fromApi(obj.optString("vibe", "auto")),
                mixStyle = MixStyle.fromApi(obj.optString("mix_style", "auto")),
                musicDir = obj.optString("music_dir", ""),
            )
        }

        fun parseStreamResultsJson(arr: JSONArray): List<StreamResult> {
            val out = ArrayList<StreamResult>(arr.length())
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val id = obj.optString("id", "").trim()
                if (id.isEmpty()) continue
                val duration = when {
                    obj.has("duration") && !obj.isNull("duration") -> obj.optDouble("duration", 0.0)
                    obj.has("duration_sec") && !obj.isNull("duration_sec") -> obj.optDouble("duration_sec", 0.0)
                    obj.has("durationSec") && !obj.isNull("durationSec") -> obj.optDouble("durationSec", 0.0)
                    else -> 0.0
                }.toFloat().coerceAtLeast(0f)

                val url = optNonBlankString(obj, "url") ?: optNonBlankString(obj, "permalink")
                val artwork = optNonBlankString(obj, "artwork")
                    ?: optNonBlankString(obj, "artworkUrl")
                    ?: optNonBlankString(obj, "artwork_url")

                out += StreamResult(
                    id = id,
                    title = obj.optString("title", "Untitled").ifBlank { "Untitled" },
                    artist = obj.optString("artist", "Unknown Artist").ifBlank { "Unknown Artist" },
                    durationSec = duration,
                    url = url,
                    platform = obj.optString("platform", "youtube").ifBlank { "youtube" },
                    artworkUrl = artwork,
                )
            }
            return out
        }

        fun parseDjCommandResultJson(obj: JSONObject, baseUrl: String): DjCommandResult {
            val cleanBase = baseUrl.trimEnd('/')
            val ok = if (obj.has("ok") && !obj.isNull("ok")) obj.optBoolean("ok", true) else true
            val action = optNonBlankString(obj, "action")
            val trackId = when {
                obj.has("track_id") && !obj.isNull("track_id") -> obj.optLong("track_id", -1L).takeIf { it > 0L }
                obj.has("trackId") && !obj.isNull("trackId") -> obj.optLong("trackId", -1L).takeIf { it > 0L }
                else -> null
            }

            val rawReply = obj.opt("reply")
            val replyText: String
            val rawAudioUrl: String?
            if (rawReply is JSONObject) {
                replyText = rawReply.optString("text", "").ifBlank { obj.optString("heard", "") }
                rawAudioUrl = optNonBlankString(rawReply, "audio_url")
                    ?: optNonBlankString(obj, "audio_url")
                    ?: optNonBlankString(obj, "voiceAudioUrl")
            } else {
                replyText = if (rawReply == null || rawReply == JSONObject.NULL) "" else rawReply.toString()
                rawAudioUrl = optNonBlankString(obj, "audio_url") ?: optNonBlankString(obj, "voiceAudioUrl")
            }

            val resolvedVoiceUrl = when {
                rawAudioUrl == null -> null
                rawAudioUrl.startsWith("http://", ignoreCase = true) ||
                    rawAudioUrl.startsWith("https://", ignoreCase = true) -> rawAudioUrl
                rawAudioUrl.startsWith("/") -> "$cleanBase$rawAudioUrl"
                else -> "$cleanBase/$rawAudioUrl"
            }

            return DjCommandResult(
                ok = ok,
                reply = replyText,
                action = action,
                voiceAudioUrl = resolvedVoiceUrl,
                trackId = trackId,
            )
        }

        private fun optNonBlankString(obj: JSONObject, key: String): String? {
            if (!obj.has(key) || obj.isNull(key)) return null
            val v = obj.optString(key, "").trim()
            return if (v.isEmpty() || v.equals("null", ignoreCase = true)) null else v
        }

        private fun expandBarsToPeaks(
            bars: JSONArray,
            seed: Long,
            energy: Float,
            bucketCount: Int,
        ): List<Float> {
            val rng = Random(seed)
            val len = bars.length()
            return List(bucketCount) { i ->
                val barIdx = ((i.toFloat() / bucketCount) * len).toInt().coerceIn(0, len - 1)
                val barVal = bars.optDouble(barIdx, energy.toDouble()).toFloat().coerceIn(0.08f, 1f)
                val mod = 0.85f + rng.nextFloat() * 0.25f
                (barVal * mod).coerceIn(0.05f, 1f)
            }
        }

        private fun resolveArtistTitle(
            rawArtist: String,
            rawTitle: String,
            displayName: String,
        ): Pair<String, String> {
            val cleanArtist = if (rawArtist.equals("<unknown>", ignoreCase = true)) "" else rawArtist
            val baseTitle = rawTitle.ifBlank { displayName.ifBlank { "Untitled Track" } }
            if (cleanArtist.isNotBlank()) return cleanArtist to baseTitle
            val dashSplit = baseTitle.split(" - ", limit = 2)
            return if (dashSplit.size == 2) {
                dashSplit[0].trim() to dashSplit[1].trim()
            } else {
                "Local Artist" to baseTitle
            }
        }

        private fun inferGenreFromBpm(bpm: Float, energy: Float): String = when {
            bpm in 108f..117f -> "Amapiano"
            bpm in 118f..126f && energy >= 0.7f -> "Afro House"
            bpm in 118f..126f -> "Deep House"
            bpm >= 127f -> "Tech House"
            else -> "Afrobeats"
        }
    }
}
