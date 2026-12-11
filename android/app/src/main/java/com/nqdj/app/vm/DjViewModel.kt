package com.nqdj.app.vm

import android.Manifest
import android.app.Application
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.nqdj.app.ai.NqDjStandaloneAi
import com.nqdj.app.ai.YouTubeBraveEngine
import com.nqdj.app.audio.NativeDjEngine
import com.nqdj.app.data.NqDjRepository
import com.nqdj.app.model.AiDecision
import com.nqdj.app.model.AvatarMood
import com.nqdj.app.model.AvatarState
import com.nqdj.app.model.DeckId
import com.nqdj.app.model.DeckState
import com.nqdj.app.model.DjCommandResult
import com.nqdj.app.model.DjMath
import com.nqdj.app.model.EqState
import com.nqdj.app.model.MixStyle
import com.nqdj.app.model.OrderQueueItem
import com.nqdj.app.model.ServerHealth
import com.nqdj.app.model.SmartCrateSummary
import com.nqdj.app.model.StemMode
import com.nqdj.app.model.StreamResult
import com.nqdj.app.model.Track
import com.nqdj.app.model.Vibe
import com.nqdj.app.model.VuLevels
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs

data class QueuedTrackItem(
    val queueItem: OrderQueueItem,
    val track: Track,
)

class DjViewModel(application: Application) : AndroidViewModel(application) {

    private val repository = NqDjRepository(
        context = application.applicationContext,
        initialBaseUrl = DEFAULT_SERVER_DISPLAY_URL,
    )

    private val prefs = application.getSharedPreferences("nqdj_prefs", Context.MODE_PRIVATE)

    private val _groqApiKey = MutableStateFlow(prefs.getString("groq_api_key", "") ?: "")
    val groqApiKey: StateFlow<String> = _groqApiKey.asStateFlow()

    private val _jevApiKey = MutableStateFlow(prefs.getString("jev_api_key", "") ?: "")
    val jevApiKey: StateFlow<String> = _jevApiKey.asStateFlow()

    private val _listenerName = MutableStateFlow(prefs.getString("listener_name", "NQ") ?: "NQ")
    val listenerName: StateFlow<String> = _listenerName.asStateFlow()

    val aiKeysReady: Boolean
        get() = NqDjStandaloneAi.hasAiKeys(_groqApiKey.value, _jevApiKey.value)

    private val engine = NativeDjEngine(
        context = application.applicationContext,
        repository = repository,
    )

    // Audio engine state proxies
    val deckA: StateFlow<DeckState> = engine.deckAState
    val deckB: StateFlow<DeckState> = engine.deckBState
    val crossfader: StateFlow<Float> = engine.crossfader
    val masterVolume: StateFlow<Float> = engine.masterVolume
    val vuLevels: StateFlow<VuLevels> = engine.vuLevels
    val vuLevel: StateFlow<Float> = engine.vuLevel
    val masterBpm: StateFlow<Float> = engine.masterBpm
    val liveDeckId: StateFlow<DeckId?> = engine.liveDeckId
    val autoDjEnabled: StateFlow<Boolean> = engine.autoDjEnabled
    val vibe: StateFlow<Vibe> = engine.vibe
    val mixStyle: StateFlow<MixStyle> = engine.mixStyle
    val autoTransitionProgress: StateFlow<Float?> = engine.autoTransitionProgress

    // Library, crate, sync, queue & AI decision state
    private val _tracks = MutableStateFlow<List<Track>>(emptyList())
    val tracks: StateFlow<List<Track>> = _tracks.asStateFlow()

    private val _selectedCrate = MutableStateFlow("ALL")
    val selectedCrate: StateFlow<String> = _selectedCrate.asStateFlow()

    private val _searchQuery = MutableStateFlow("")
    val searchQuery: StateFlow<String> = _searchQuery.asStateFlow()

    private val _serverUrl = MutableStateFlow(DEFAULT_SERVER_DISPLAY_URL)
    val serverUrl: StateFlow<String> = _serverUrl.asStateFlow()

    val serverOnline: StateFlow<Boolean> = repository.serverOnline

    private val _serverHealth = MutableStateFlow<ServerHealth?>(null)
    val serverHealth: StateFlow<ServerHealth?> = _serverHealth.asStateFlow()

    private val _isSyncing = MutableStateFlow(false)
    val isSyncing: StateFlow<Boolean> = _isSyncing.asStateFlow()

    private val _hasAudioPermission = MutableStateFlow(checkAudioPermissionGranted())
    val hasAudioPermission: StateFlow<Boolean> = _hasAudioPermission.asStateFlow()

    private val _orderQueue = MutableStateFlow<List<OrderQueueItem>>(emptyList())
    val orderQueue: StateFlow<List<OrderQueueItem>> = _orderQueue.asStateFlow()

    private val _aiDecisions = MutableStateFlow<List<AiDecision>>(emptyList())
    val aiDecisions: StateFlow<List<AiDecision>> = _aiDecisions.asStateFlow()

    private val _statusMessage = MutableStateFlow<String?>(null)
    val statusMessage: StateFlow<String?> = _statusMessage.asStateFlow()

    // YouTube / TikTok streaming & NQ Avatar state
    private val _librarySourceTab = MutableStateFlow("CRATES")
    val librarySourceTab: StateFlow<String> = _librarySourceTab.asStateFlow()

    private val _streamQuery = MutableStateFlow("")
    val streamQuery: StateFlow<String> = _streamQuery.asStateFlow()

    private val _streamResults = MutableStateFlow<List<StreamResult>>(emptyList())
    val streamResults: StateFlow<List<StreamResult>> = _streamResults.asStateFlow()

    private val _isSearchingStreams = MutableStateFlow(false)
    val isSearchingStreams: StateFlow<Boolean> = _isSearchingStreams.asStateFlow()

    private val _addingStreamId = MutableStateFlow<String?>(null)
    val addingStreamId: StateFlow<String?> = _addingStreamId.asStateFlow()

    private val _streamStatusMessage = MutableStateFlow<String?>(null)
    val streamStatusMessage: StateFlow<String?> = _streamStatusMessage.asStateFlow()

    private val _ytMusicWebMode = MutableStateFlow(false)
    val ytMusicWebMode: StateFlow<Boolean> = _ytMusicWebMode.asStateFlow()

    private val _autoSendWebToDecks = MutableStateFlow(prefs.getBoolean("auto_send_web_to_decks", true))
    val autoSendWebToDecks: StateFlow<Boolean> = _autoSendWebToDecks.asStateFlow()

    private val _avatarState = MutableStateFlow(AvatarState())
    val avatarState: StateFlow<AvatarState> = _avatarState.asStateFlow()

    val liveDeckState: StateFlow<DeckState> = combine(
        deckA,
        deckB,
        liveDeckId,
        crossfader,
    ) { a, b, live, xfade ->
        resolveLiveDeckState(a, b, live, xfade)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), DeckState(id = DeckId.A))

    val smartCrates: StateFlow<List<SmartCrateSummary>> = combine(
        _tracks,
        liveDeckState,
    ) { allTracks, live ->
        val ref = live.track
        DjMath.computeSmartCrates(allTracks, ref?.camelot, ref?.bpm)
    }.stateIn(
        viewModelScope,
        SharingStarted.WhileSubscribed(5_000),
        listOf(SmartCrateSummary("ALL", "ALL CRATE", 0)),
    )

    val filteredTracks: StateFlow<List<Track>> = combine(
        _tracks,
        _selectedCrate,
        _searchQuery,
        liveDeckState,
    ) { allTracks, crate, query, live ->
        val ref = live.track
        val crated = DjMath.filterByCrate(allTracks, crate, ref?.camelot, ref?.bpm)
        val q = query.trim().lowercase()
        if (q.isEmpty()) {
            crated
        } else {
            crated.filter { t ->
                t.title.lowercase().contains(q) ||
                    t.artist.lowercase().contains(q) ||
                    t.genre.lowercase().contains(q) ||
                    t.camelot.lowercase().contains(q) ||
                    t.bpm.toInt().toString().contains(q)
            }
        }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    val queuedTracks: StateFlow<List<QueuedTrackItem>> = combine(
        _orderQueue,
        _tracks,
    ) { queue, allTracks ->
        val byId = allTracks.associateBy { it.id }
        queue.sortedBy { it.pos }.mapNotNull { item ->
            val track = byId[item.trackId] ?: return@mapNotNull null
            QueuedTrackItem(item, track)
        }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    private var localDecisionSeq = -1L
    private var avatarCommandToken = 0L
    private val playedHistory = ArrayDeque<Long>()

    init {
        engine.onAutoMixNeeded = { fromDeck, toDeck ->
            viewModelScope.launch {
                performAutoNextMix(fromDeck, toDeck)
            }
        }
        engine.onTransitionCompleted = { clearedDeck, liveDeck ->
            val liveTrack = (if (liveDeck == DeckId.A) deckA.value else deckB.value).track
            if (liveTrack != null) markTrackPlayed(liveTrack.id)
            if (autoDjEnabled.value) {
                viewModelScope.launch {
                    preloadNextOnIdleDeck(clearedDeck, liveDeck)
                }
            }
        }
        engine.onDeckEnded = { deckId ->
            viewModelScope.launch {
                val endedTrack = if (deckId == DeckId.A) deckA.value.track else deckB.value.track
                if (endedTrack != null) {
                    markTrackPlayed(endedTrack.id)
                }
                if (autoDjEnabled.value && autoTransitionProgress.value == null) {
                    val otherId = if (deckId == DeckId.A) DeckId.B else DeckId.A
                    val otherDeck = if (otherId == DeckId.A) deckA.value else deckB.value
                    if (otherDeck.track != null && !otherDeck.playing && engine.isPreloadedAsNext(otherId)) {
                        engine.setCrossfader(if (otherId == DeckId.A) 0f else 1f)
                        engine.play(otherId)
                        engine.markPreloadedAsNext(otherId, false)
                        markTrackPlayed(otherDeck.track.id)
                        preloadNextOnIdleDeck(deckId, otherId)
                    } else if (!otherDeck.playing) {
                        val nextTrack = pickNextQueueOrAiTrack(endedTrack)
                        if (nextTrack != null) {
                            engine.loadTrack(otherId, nextTrack, asNextPreload = false)
                            markTrackPlayed(nextTrack.id)
                            engine.setCrossfader(if (otherId == DeckId.A) 0f else 1f)
                            engine.play(otherId)
                            preloadNextOnIdleDeck(deckId, otherId)
                        }
                    }
                }
            }
        }
        engine.onTransitionStarted = { _, _, outTrack, inTrack ->
            viewModelScope.launch {
                announceVoiceTransition(outTrack?.id, inTrack, "next")
            }
        }
        viewModelScope.launch {
            combine(
                deckA,
                deckB,
                autoTransitionProgress,
                serverOnline,
                autoDjEnabled,
            ) { a, b, transProg, online, autoDj ->
                val targetMood = computeSyncedMood(a, b, transProg, online)
                targetMood to autoDj
            }.collect { (targetMood, autoDj) ->
                _avatarState.update { current ->
                    val nextOnAir = autoDj || (current.mood == AvatarMood.TALKING && current.onAir)
                    if (current.mood == AvatarMood.TALKING || current.mood == AvatarMood.THINKING) {
                        current.copy(onAir = nextOnAir)
                    } else {
                        current.copy(
                            mood = targetMood,
                            onAir = nextOnAir,
                            line = null,
                        )
                    }
                }
            }
        }
        refreshLibrary()
    }

    fun checkAudioPermissionGranted(): Boolean {
        val ctx = getApplication<Application>().applicationContext
        val permission = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            Manifest.permission.READ_MEDIA_AUDIO
        } else {
            Manifest.permission.READ_EXTERNAL_STORAGE
        }
        return ContextCompat.checkSelfPermission(ctx, permission) == PackageManager.PERMISSION_GRANTED
    }

    fun onAudioPermissionResult(granted: Boolean) {
        _hasAudioPermission.value = granted
        if (granted) {
            refreshLibrary(forceLocalRescan = true)
        }
    }

    fun updateServerUrl(rawUrl: String) {
        val displayUrl = NqDjRepository.normalizeBaseUrl(rawUrl.ifBlank { DEFAULT_SERVER_DISPLAY_URL })
        _serverUrl.value = displayUrl
        repository.setServerUrl(displayUrl)
        refreshLibrary(forceLocalRescan = false, autoDiscover = false)
    }

    fun refreshLibrary(forceLocalRescan: Boolean = true, autoDiscover: Boolean = true) {
        viewModelScope.launch {
            _isSyncing.value = true
            try {
                val health = if (autoDiscover) {
                    repository.autoDiscoverServer()
                } else {
                    repository.checkHealth()
                }
                _serverHealth.value = health
                _serverUrl.value = repository.baseUrl.value

                val remoteTracks = repository.fetchLibrary(includeLocalFallback = false)
                val localTracks = if (_hasAudioPermission.value || forceLocalRescan) {
                    if (_hasAudioPermission.value) repository.scanLocalAudio() else emptyList()
                } else {
                    emptyList()
                }

                val merged = mergeLibraries(remoteTracks, localTracks)
                _tracks.value = merged

                if (health != null && health.ok) {
                    val remoteQueue = repository.fetchOrderQueue()
                    if (remoteQueue.isNotEmpty()) {
                        _orderQueue.value = remoteQueue
                    } else if (_orderQueue.value.isEmpty() && merged.isNotEmpty()) {
                        _orderQueue.value = buildInitialQueue(merged)
                    }
                    val remoteDecisions = repository.fetchDecisions(limit = 30)
                    if (remoteDecisions.isNotEmpty()) {
                        _aiDecisions.value = remoteDecisions
                    }
                    setStatus("Synced ${merged.size} tracks (${remoteTracks.size} server, ${localTracks.size} device)")
                } else {
                    if (_orderQueue.value.isEmpty() && merged.isNotEmpty()) {
                        _orderQueue.value = buildInitialQueue(merged)
                    }
                    if (merged.isNotEmpty()) {
                        setStatus("Local mode: ${merged.size} device tracks ready")
                    }
                }
            } finally {
                _isSyncing.value = false
            }
        }
    }

    fun rescanLocalAudio() {
        _hasAudioPermission.value = checkAudioPermissionGranted()
        refreshLibrary(forceLocalRescan = true)
    }

    fun selectSmartCrate(crateId: String) {
        _selectedCrate.value = crateId
    }

    fun updateSearchQuery(query: String) {
        _searchQuery.value = query
    }

    fun clearStatusMessage() {
        _statusMessage.value = null
    }

    private fun setStatus(msg: String) {
        _statusMessage.value = msg
    }

    // --- YouTube / TikTok Streaming & NQ Avatar Commands ---

    fun setLibrarySourceTab(tab: String) {
        _librarySourceTab.value = if (tab.equals("YOUTUBE", ignoreCase = true)) "YOUTUBE" else "CRATES"
    }

    fun updateStreamQuery(query: String) {
        _streamQuery.value = query
    }

    fun updateAiSettings(groqKey: String, jevKey: String, listener: String) {
        val cleanGroq = groqKey.trim()
        val cleanJev = jevKey.trim()
        val cleanListener = listener.trim().ifEmpty { "NQ" }
        prefs.edit()
            .putString("groq_api_key", cleanGroq)
            .putString("jev_api_key", cleanJev)
            .putString("listener_name", cleanListener)
            .apply()
        _groqApiKey.value = cleanGroq
        _jevApiKey.value = cleanJev
        _listenerName.value = cleanListener
        _avatarState.update { it.copy(listenerName = cleanListener) }
        setStatus("AI keys & booth profile saved")
    }

    fun triggerSamplerPad(padId: String) {
        engine.triggerSamplerPad(padId)
    }

    fun setYtMusicWebMode(enabled: Boolean) {
        _ytMusicWebMode.value = enabled
    }

    fun setAutoSendWebToDecks(enabled: Boolean) {
        _autoSendWebToDecks.value = enabled
        prefs.edit().putBoolean("auto_send_web_to_decks", enabled).apply()
        setStatus(if (enabled) "YT Music Auto-Send to Decks ON" else "Manual deck selection")
    }

    fun sendCapturedWebTrack(
        videoId: String,
        title: String,
        capturedStreamUrl: String?,
        targetDeck: DeckId? = null,
    ) {
        val chosenDeck = targetDeck ?: resolveIdleOrNextDeck()
        val item = StreamResult(
            id = "yt_$videoId",
            title = YouTubeBraveEngine.cleanWebPageTitle(title, "YouTube Music $videoId"),
            artist = "YouTube Music",
            durationSec = 210f,
            url = "https://music.youtube.com/watch?v=$videoId",
            platform = "youtube_music",
        )
        viewModelScope.launch {
            _addingStreamId.value = item.id
            _streamStatusMessage.value = "Auto-sending ${item.title} -> Deck ${chosenDeck.name}..."
            try {
                val track = resolveWebTrackWithHint(item, videoId, capturedStreamUrl)
                if (track != null) {
                    loadResolvedTrackToDeck(track, chosenDeck)
                    _streamStatusMessage.value = "Spinning ${track.title} on Deck ${chosenDeck.name}"
                } else {
                    _streamStatusMessage.value = "Could not extract audio for ${item.title}"
                }
            } finally {
                _addingStreamId.value = null
            }
        }
    }

    fun queueCapturedWebTrack(
        videoId: String,
        title: String,
        capturedStreamUrl: String?,
    ) {
        val item = StreamResult(
            id = "yt_$videoId",
            title = YouTubeBraveEngine.cleanWebPageTitle(title, "YouTube Music $videoId"),
            artist = "YouTube Music",
            durationSec = 210f,
            url = "https://music.youtube.com/watch?v=$videoId",
            platform = "youtube_music",
        )
        viewModelScope.launch {
            _addingStreamId.value = item.id
            _streamStatusMessage.value = "Caching ${item.title} for Queue..."
            try {
                val track = resolveWebTrackWithHint(item, videoId, capturedStreamUrl)
                if (track != null) {
                    registerStandaloneTrack(track)
                    addToQueue(track, pinNext = false)
                    _streamStatusMessage.value = "Queued ${track.title}"
                } else {
                    _streamStatusMessage.value = "Could not cache ${item.title}"
                }
            } finally {
                _addingStreamId.value = null
            }
        }
    }

    private fun resolveIdleOrNextDeck(): DeckId {
        val a = deckA.value
        val b = deckB.value
        return when {
            !a.playing && a.track == null -> DeckId.A
            !b.playing && b.track == null -> DeckId.B
            a.playing && !b.playing -> DeckId.B
            b.playing && !a.playing -> DeckId.A
            else -> DeckId.A
        }
    }

    private suspend fun resolveWebTrackWithHint(
        item: StreamResult,
        videoId: String,
        capturedStreamUrl: String?,
    ): Track? {
        val ctx = getApplication<Application>().applicationContext
        if (!capturedStreamUrl.isNullOrBlank()) {
            val cached = YouTubeBraveEngine.downloadAudioStreamToCache(
                urlString = capturedStreamUrl,
                context = ctx,
                videoId = videoId,
            )
            if (cached != null) {
                return buildStandaloneStreamTrack(item, cached.absolutePath, "youtube_music")
            }
        }
        return resolveStreamItemToTrack(item)
    }

    fun loadAudiusTrending(genre: String? = null) {
        viewModelScope.launch {
            _isSearchingStreams.value = true
            _streamStatusMessage.value = if (genre.isNullOrBlank()) {
                "Loading YouTube Music & Audius hits..."
            } else {
                "Loading $genre mixes..."
            }
            try {
                val results = coroutineScope {
                    val ytmDef = async {
                        NqDjStandaloneAi.searchYouTubeMusicDirect(
                            genre?.takeIf { it.isNotBlank() } ?: "Amapiano 2025",
                            limit = 12,
                        )
                    }
                    val audiusDef = async {
                        NqDjStandaloneAi.fetchAudiusTrending(genre, limit = 15)
                    }
                    (ytmDef.await() + audiusDef.await()).distinctBy { "${it.platform}_${it.id}" }
                }
                _streamResults.value = results
                _streamStatusMessage.value = if (results.isEmpty()) {
                    "Could not reach YouTube Music / Audius — check internet"
                } else {
                    null
                }
            } finally {
                _isSearchingStreams.value = false
            }
        }
    }

    fun searchYouTube(query: String) {
        _streamQuery.value = query
        val trimmed = query.trim()
        if (trimmed.isEmpty()) {
            loadAudiusTrending(null)
            return
        }
        viewModelScope.launch {
            _isSearchingStreams.value = true
            _streamStatusMessage.value = "Searching YouTube Music & Audius..."
            try {
                if (!serverOnline.value) {
                    repository.autoDiscoverServer()
                    _serverUrl.value = repository.baseUrl.value
                }
                val combined = mutableListOf<StreamResult>()
                if (serverOnline.value) {
                    combined += repository.searchStreams(trimmed)
                } else {
                    // Standalone parallel lookup: YouTube Music (WEB_REMIX) + Audius Open Network
                    coroutineScope {
                        val ytDef = async { NqDjStandaloneAi.searchYouTubeDirect(trimmed, limit = 15) }
                        val audiusDef = async { NqDjStandaloneAi.searchAudius(trimmed, limit = 10) }
                        combined += ytDef.await()
                        combined += audiusDef.await()
                    }
                }
                _streamResults.value = combined.distinctBy { "${it.platform}_${it.id}" }
                _streamStatusMessage.value = if (combined.isEmpty()) {
                    "No streams found for \"$trimmed\""
                } else {
                    null
                }
            } finally {
                _isSearchingStreams.value = false
            }
        }
    }

    private fun buildStandaloneStreamTrack(
        item: StreamResult,
        playableUri: String,
        sourceTag: String,
    ): Track {
        val cleanArtist = item.artist.substringBefore(" · ").trim().ifBlank { sourceTag }
        val estDur = if (item.durationSec > 10f) item.durationSec else 210f
        val stableId = -kotlin.math.abs(item.id.hashCode().toLong()) - 50_000L
        return Track(
            id = stableId,
            title = item.title,
            artist = cleanArtist,
            genre = sourceTag,
            bpm = if (sourceTag == "audius") 114f else 116f,
            camelot = "8A",
            energy = 0.70f,
            durationSec = estDur,
            introEndSec = 24f,
            outroStartSec = kotlin.math.max(40f, estDur - 24f),
            uri = playableUri,
            source = sourceTag,
        )
    }

    private suspend fun resolveStreamItemToTrack(item: StreamResult): Track? {
        if (item.platform.equals("audius", ignoreCase = true) && !item.url.isNullOrBlank()) {
            return buildStandaloneStreamTrack(item, item.url, "audius")
        }
        if (serverOnline.value) {
            repository.addStreamTrack(item.id, item.url)?.let { return it }
        }
        // Brave-style standalone Chromium extraction -> Piped fallback directly on phone
        val ctx = getApplication<Application>().applicationContext
        val directAudioPath = NqDjStandaloneAi.resolveYouTubeDirectAudioUrl(
            videoIdOrUrl = item.url ?: item.id,
            context = ctx,
        ) ?: return null
        val srcTag = if (item.platform.contains("music", ignoreCase = true)) "youtube_music" else "youtube"
        return buildStandaloneStreamTrack(item, directAudioPath, srcTag)
    }

    private fun registerStandaloneTrack(track: Track) {
        _tracks.update { prev ->
            val filtered = prev.filterNot { it.id == track.id }
            listOf(track) + filtered
        }
    }

    private suspend fun loadResolvedTrackToDeck(track: Track, deckId: DeckId) {
        if (serverOnline.value) {
            refreshLibrary(forceLocalRescan = false, autoDiscover = false)
        } else {
            registerStandaloneTrack(track)
        }
        engine.loadTrack(deckId, track)
        if (!deckA.value.playing && !deckB.value.playing) {
            engine.setCrossfader(if (deckId == DeckId.A) 0f else 1f)
        }
        engine.play(deckId)
        markTrackPlayed(track.id)
        setStatus("Spinning ${track.title} on Deck ${deckId.name}")
    }

    fun loadYouTubeToDeck(item: StreamResult, deckId: DeckId) {
        viewModelScope.launch {
            _addingStreamId.value = item.id
            _streamStatusMessage.value = "Extracting & caching ${item.title}..."
            try {
                if (!serverOnline.value) {
                    repository.autoDiscoverServer()
                    _serverUrl.value = repository.baseUrl.value
                }
                val track = resolveStreamItemToTrack(item)
                if (track != null) {
                    loadResolvedTrackToDeck(track, deckId)
                    _streamStatusMessage.value = null
                } else {
                    _streamStatusMessage.value = "Stream unavailable for ${item.title} — try another or YT Music Web"
                    setStatus("Stream load failed")
                }
            } finally {
                _addingStreamId.value = null
            }
        }
    }

    fun queueYouTubeTrack(item: StreamResult) {
        viewModelScope.launch {
            _addingStreamId.value = item.id
            _streamStatusMessage.value = "Caching ${item.title} to queue..."
            try {
                val track = resolveStreamItemToTrack(item)
                if (track != null) {
                    if (serverOnline.value) {
                        refreshLibrary(forceLocalRescan = false, autoDiscover = false)
                    } else {
                        registerStandaloneTrack(track)
                    }
                    addToQueue(track, pinNext = false)
                    _streamStatusMessage.value = null
                } else {
                    _streamStatusMessage.value = "Could not buffer ${item.title}"
                }
            } finally {
                _addingStreamId.value = null
            }
        }
    }

    fun startYouTubeRadio(query: String) {
        val trimmed = query.trim().ifEmpty { _streamQuery.value.trim() }
        viewModelScope.launch {
            _isSearchingStreams.value = true
            _streamStatusMessage.value = "Starting YouTube Music & Audius Radio..."
            try {
                if (!serverOnline.value) {
                    repository.autoDiscoverServer()
                    _serverUrl.value = repository.baseUrl.value
                }
                if (serverOnline.value && repository.startRadioStation(trimmed.ifBlank { null }, "stream")) {
                    refreshLibrary(forceLocalRescan = false, autoDiscover = false)
                    setAutoDjEnabled(true)
                    _streamStatusMessage.value = "Auto Radio live — mixing nonstop!"
                    return@launch
                }

                // Instant Standalone Radio: search YT Music + Audius in parallel
                val seedQuery = trimmed.ifBlank { "Amapiano 2025" }
                val picked = coroutineScope {
                    val ytmDef = async { NqDjStandaloneAi.searchYouTubeMusicDirect(seedQuery, limit = 8) }
                    val audDef = async {
                        if (trimmed.isBlank()) {
                            NqDjStandaloneAi.fetchAudiusTrending("Electronic", limit = 6)
                        } else {
                            NqDjStandaloneAi.searchAudius(trimmed, limit = 6)
                        }
                    }
                    (ytmDef.await() + audDef.await()).distinctBy { "${it.platform}_${it.id}" }
                }

                _streamResults.value = picked
                var firstPlayable: Track? = null
                var startIdx = 0
                for (i in picked.indices) {
                    val candidate = picked[i]
                    val resolved = resolveStreamItemToTrack(candidate)
                    if (resolved != null) {
                        firstPlayable = resolved
                        startIdx = i + 1
                        break
                    }
                }

                if (firstPlayable == null) {
                    _streamStatusMessage.value = "No streams reachable — check internet"
                    return@launch
                }

                registerStandaloneTrack(firstPlayable)
                _orderQueue.value = listOf(
                    OrderQueueItem(trackId = firstPlayable.id, pos = 0, energy = firstPlayable.energy, played = false),
                )
                setAutoDjEnabled(true)
                _streamStatusMessage.value = "Radio live: ${firstPlayable.title} — preloading next mixes..."
                recordLocalDecision(
                    kind = "radio",
                    answer = if (trimmed.isNotBlank()) "YT MUSIC RADIO: $trimmed" else "YT MUSIC RADIO",
                    reason = "Spinning ${firstPlayable.title}; preloading next tracks silently",
                )
                setStatus("Auto Radio ON")

                // Preload remaining tracks in background while Track 1 is already spinning on Deck A!
                val remaining = picked.drop(startIdx).take(5)
                viewModelScope.launch {
                    var preloadedCount = 1
                    for (nextItem in remaining) {
                        val t = resolveStreamItemToTrack(nextItem) ?: continue
                        registerStandaloneTrack(t)
                        addToQueue(t, pinNext = false)
                        preloadedCount++
                    }
                    _streamStatusMessage.value = "Radio locked ($preloadedCount tracks ready)"
                }
            } finally {
                _isSearchingStreams.value = false
            }
        }
    }

    fun askNqDj(prompt: String) {
        val cleanPrompt = prompt.trim()
        if (cleanPrompt.isEmpty()) return
        val token = ++avatarCommandToken

        viewModelScope.launch {
            _avatarState.update {
                it.copy(
                    mood = AvatarMood.THINKING,
                    line = null,
                    commandReply = null,
                )
            }
            if (!serverOnline.value) {
                repository.autoDiscoverServer()
                _serverUrl.value = repository.baseUrl.value
            }

            val liveTrack = liveDeckState.value.track
            val backendResult = if (serverOnline.value) {
                repository.sendDjCommand(cleanPrompt, liveTrack?.id)
            } else {
                null
            }
            if (token != avatarCommandToken) return@launch

            if (backendResult != null) {
                val replyText = backendResult.reply.ifBlank { "Sharp." }
                _avatarState.update {
                    it.copy(
                        mood = AvatarMood.TALKING,
                        line = replyText,
                        commandReply = replyText,
                        onAir = autoDjEnabled.value || !backendResult.voiceAudioUrl.isNullOrBlank(),
                    )
                }
                if (!backendResult.voiceAudioUrl.isNullOrBlank()) {
                    engine.playVoiceUrl(backendResult.voiceAudioUrl)
                } else {
                    engine.speakTextFallback(replyText)
                }
                recordLocalDecision(
                    kind = "voice",
                    answer = backendResult.action?.uppercase() ?: "NQ DJ",
                    reason = replyText,
                )
                if (!backendResult.action.isNullOrBlank()) {
                    handleDjCommandAction(backendResult)
                    refreshLibrary(forceLocalRescan = false, autoDiscover = false)
                }
                delay(5500L)
            } else {
                // 100% Standalone On-Phone AI (direct Groq LLM + Orpheus TTS + Android TTS fallback)
                val parsed = NqDjStandaloneAi.parseCommand(
                    rawText = cleanPrompt,
                    tracks = _tracks.value,
                    currentTrack = liveTrack,
                    listenerName = _listenerName.value,
                )
                val nextTrack = _orderQueue.value
                    .firstOrNull { !it.played }
                    ?.let { qi -> _tracks.value.firstOrNull { it.id == qi.trackId } }
                val replyText = if (parsed.replyText.isNotBlank()) {
                    parsed.replyText
                } else {
                    NqDjStandaloneAi.askGroqReply(
                        userPrompt = cleanPrompt,
                        currentTrack = liveTrack,
                        nextTrack = nextTrack,
                        listenerName = _listenerName.value,
                        groqApiKeyOverride = _groqApiKey.value,
                    )
                }

                _avatarState.update {
                    it.copy(
                        mood = AvatarMood.TALKING,
                        line = replyText,
                        commandReply = replyText,
                        onAir = true,
                    )
                }
                recordLocalDecision(
                    kind = "groq_ai",
                    answer = parsed.action.uppercase(),
                    reason = replyText,
                )

                val ctx = getApplication<Application>().applicationContext
                val wav = NqDjStandaloneAi.synthesizeGroqVoiceWav(
                    text = replyText,
                    cacheDir = ctx.cacheDir,
                    groqApiKeyOverride = _groqApiKey.value,
                )
                if (wav != null) {
                    engine.playVoiceUrl(wav.absolutePath)
                } else {
                    engine.speakTextFallback(replyText)
                }

                if (parsed.action == "search_stream" && !parsed.searchQuery.isNullOrBlank()) {
                    _librarySourceTab.value = "YOUTUBE"
                    searchYouTube(parsed.searchQuery)
                } else if (parsed.action != "chat") {
                    if (parsed.volumeDelta != null) {
                        engine.setMasterVolume((masterVolume.value + parsed.volumeDelta).coerceIn(0.05f, 1f))
                    }
                    if (!parsed.vibeApi.isNullOrBlank()) {
                        setVibe(Vibe.fromApi(parsed.vibeApi))
                    }
                    handleDjCommandAction(
                        DjCommandResult(
                            ok = true,
                            reply = replyText,
                            action = parsed.action,
                            trackId = parsed.trackId,
                        ),
                    )
                }
                delay(5200L)
            }

            if (token == avatarCommandToken) {
                _avatarState.update {
                    it.copy(
                        mood = computeSyncedMood(),
                        line = null,
                        onAir = autoDjEnabled.value,
                    )
                }
            }
        }
    }

    private fun handleDjCommandAction(result: DjCommandResult) {
        when (result.action?.lowercase()) {
            "mix_now", "next", "skip", "switch", "smart_fade", "smart_transition", "fade_out", "pick_another" -> {
                if (result.action.equals("smart_fade", true)) setMixStyle(MixStyle.SMART_FADE)
                else if (result.action.equals("smart_transition", true)) setMixStyle(MixStyle.SMART_TRANSITION)
                else if (result.action.equals("fade_out", true)) setMixStyle(MixStyle.FADE_OUT)
                mixNow()
            }
            "auto_on" -> if (!autoDjEnabled.value) setAutoDjEnabled(true)
            "auto_off" -> if (autoDjEnabled.value) setAutoDjEnabled(false)
            "smart_order" -> reoptimizeQueue()
            "pause" -> pause(resolveActiveDeckId())
            "play" -> {
                val liveId = resolveActiveDeckId()
                val live = if (liveId == DeckId.A) deckA.value else deckB.value
                if (live.track != null) {
                    play(liveId)
                } else {
                    setAutoDjEnabled(true)
                }
            }
            "play_track", "load" -> {
                val tid = result.trackId ?: return
                val target = _tracks.value.firstOrNull { it.id == tid } ?: return
                val targetDeck = if (!deckA.value.playing) DeckId.A else DeckId.B
                viewModelScope.launch {
                    engine.loadTrack(targetDeck, target)
                    engine.setCrossfader(if (targetDeck == DeckId.A) 0f else 1f)
                    engine.play(targetDeck)
                }
            }
        }
    }

    private fun computeSyncedMood(
        a: DeckState = deckA.value,
        b: DeckState = deckB.value,
        transProg: Float? = autoTransitionProgress.value,
        online: Boolean = serverOnline.value,
    ): AvatarMood {
        val isMixing = a.playing || b.playing || transProg != null
        val hasLoaded = a.track != null || b.track != null
        return when {
            isMixing -> AvatarMood.MIXING
            hasLoaded || online -> AvatarMood.IDLE
            else -> AvatarMood.SLEEP
        }
    }

    // --- Deck & Transport Actions ---

    fun loadTrack(deckId: DeckId, track: Track) {
        viewModelScope.launch {
            engine.loadTrack(deckId, track)
            setStatus("Loaded ${track.title} on Deck ${deckId.name}")
        }
    }

    fun play(deckId: DeckId) = engine.play(deckId)
    fun pause(deckId: DeckId) = engine.pause(deckId)
    fun togglePlay(deckId: DeckId) = engine.togglePlay(deckId)
    fun stop(deckId: DeckId) = engine.stop(deckId)
    fun seek(deckId: DeckId, positionSec: Float) = engine.seek(deckId, positionSec)
    fun nudge(deckId: DeckId, deltaSec: Float) = engine.nudge(deckId, deltaSec)
    fun cue(deckId: DeckId) = engine.cue(deckId)
    fun sync(deckId: DeckId) = engine.sync(deckId)
    fun setRate(deckId: DeckId, rate: Float) = engine.setRate(deckId, rate)
    fun setAutoPitch(deckId: DeckId, enabled: Boolean) = engine.setAutoPitch(deckId, enabled)

    // --- Mixer, EQ, Filter, FX, Loops, Hot Cues, Stems ---

    fun setEq(deckId: DeckId, high: Float? = null, mid: Float? = null, low: Float? = null) =
        engine.setEq(deckId, high, mid, low)

    fun updateEq(deckId: DeckId, eq: EqState) = engine.updateEq(deckId, eq)
    fun setFilter(deckId: DeckId, filter: Float) = engine.setFilter(deckId, filter)
    fun setGain(deckId: DeckId, gain: Float) = engine.setGain(deckId, gain)
    fun setChannelVolume(deckId: DeckId, volume: Float) = engine.setChannelVolume(deckId, volume)
    fun setCrossfader(value: Float) = engine.setCrossfader(value)
    fun setMasterVolume(value: Float) = engine.setMasterVolume(value)

    fun toggleLoop(deckId: DeckId, bars: Int) = engine.toggleLoop(deckId, bars)
    fun clearLoop(deckId: DeckId) = engine.clearLoop(deckId)
    fun toggleSlip(deckId: DeckId) = engine.toggleSlip(deckId)

    fun triggerHotCue(deckId: DeckId, index: Int, setMode: Boolean = false) =
        engine.triggerHotCue(deckId, index, setMode)

    fun clearHotCue(deckId: DeckId, index: Int) = engine.clearHotCue(deckId, index)
    fun setStemMode(deckId: DeckId, mode: StemMode) = engine.setStemMode(deckId, mode)

    fun setFxEcho(deckId: DeckId, enabled: Boolean) = engine.setFxEcho(deckId, enabled)
    fun setFxFreeze(deckId: DeckId, enabled: Boolean) = engine.setFxFreeze(deckId, enabled)
    fun setFxWash(deckId: DeckId, enabled: Boolean) = engine.setFxWash(deckId, enabled)
    fun setFxSweep(deckId: DeckId, enabled: Boolean) = engine.setFxSweep(deckId, enabled)
    fun setFxRoll(deckId: DeckId, enabled: Boolean, beats: Float = 0.25f) =
        engine.setFxRoll(deckId, enabled, beats)

    fun triggerBrake(deckId: DeckId, beats: Float = 2f) = engine.triggerBrake(deckId, beats)

    // --- AutoDJ & Set Planner Queue ---

    fun setAutoDjEnabled(enabled: Boolean) {
        engine.setAutoDjEnabled(enabled)
        recordLocalDecision(
            kind = "autodj",
            answer = if (enabled) "AUTO DJ ON" else "AUTO DJ OFF",
            reason = if (enabled) {
                "Starting autonomous set (${vibe.value.label} / ${mixStyle.value.label})"
            } else {
                "Manual booth control restored"
            },
        )
        if (!enabled) return

        viewModelScope.launch {
            if (_tracks.value.isEmpty()) {
                refreshLibrary(forceLocalRescan = true, autoDiscover = !serverOnline.value)
                delay(400L)
            }
            val a = deckA.value
            val b = deckB.value
            val anyPlaying = a.playing || b.playing
            if (!anyPlaying) {
                val firstDeck = when {
                    a.track != null -> DeckId.A
                    b.track != null -> DeckId.B
                    else -> DeckId.A
                }
                val existingTrack = if (firstDeck == DeckId.A) a.track else b.track
                val firstTrack = existingTrack ?: pickNextQueueOrAiTrack(null)
                if (firstTrack == null) {
                    setStatus("Add songs or connect NQ server to start Auto DJ")
                    return@launch
                }
                if (existingTrack == null) {
                    engine.loadTrack(firstDeck, firstTrack, asNextPreload = false)
                }
                markTrackPlayed(firstTrack.id)
                engine.setCrossfader(if (firstDeck == DeckId.A) 0f else 1f)
                engine.play(firstDeck)
                setStatus("Auto DJ live: ${firstTrack.title}")
                announceVoiceTransition(null, firstTrack, "intro")

                val idleDeck = if (firstDeck == DeckId.A) DeckId.B else DeckId.A
                preloadNextOnIdleDeck(idleDeck, firstDeck)
            } else {
                val liveId = resolveActiveDeckId()
                val idleId = if (liveId == DeckId.A) DeckId.B else DeckId.A
                val liveTrack = if (liveId == DeckId.A) deckA.value.track else deckB.value.track
                if (liveTrack != null) markTrackPlayed(liveTrack.id)
                preloadNextOnIdleDeck(idleId, liveId)
            }
        }
    }

    private suspend fun announceVoiceTransition(currentTrackId: Long?, nextTrack: Track, mode: String) {
        val currentTrack = currentTrackId?.let { id -> _tracks.value.firstOrNull { it.id == id } }
        var line: String? = null
        var audioSource: String? = null

        if (serverOnline.value) {
            val voiceRes = repository.fetchVoiceLine(currentTrackId, nextTrack.id, mode)
            if (voiceRes != null && voiceRes.reply.isNotBlank()) {
                line = voiceRes.reply
                audioSource = voiceRes.voiceAudioUrl
            }
        }

        if (line.isNullOrBlank()) {
            line = NqDjStandaloneAi.generateDjLineStandalone(
                currentTrack = currentTrack,
                nextTrack = nextTrack,
                mode = mode,
                listenerName = _listenerName.value,
                groqApiKeyOverride = _groqApiKey.value,
            )
            val ctx = getApplication<Application>().applicationContext
            audioSource = NqDjStandaloneAi.synthesizeGroqVoiceWav(
                text = line,
                cacheDir = ctx.cacheDir,
                groqApiKeyOverride = _groqApiKey.value,
            )?.absolutePath
        }

        val finalLine = line?.trim()?.takeIf { it.isNotEmpty() } ?: return
        val token = ++avatarCommandToken
        _avatarState.update {
            it.copy(
                mood = AvatarMood.TALKING,
                line = finalLine,
                commandReply = finalLine,
                onAir = true,
            )
        }
        recordLocalDecision(kind = "dj_voice", answer = mode.uppercase(), reason = finalLine)
        if (!audioSource.isNullOrBlank()) {
            engine.playVoiceUrl(audioSource)
        } else {
            engine.speakTextFallback(finalLine)
        }
        delay(4800L)
        if (token == avatarCommandToken) {
            _avatarState.update {
                it.copy(
                    mood = computeSyncedMood(),
                    line = null,
                    onAir = autoDjEnabled.value,
                )
            }
        }
    }

    fun setVibe(vibe: Vibe) {
        engine.setVibe(vibe)
        recordLocalDecision(
            kind = "vibe",
            answer = vibe.label,
            reason = "Target energy arc updated to ${vibe.label}",
        )
    }

    fun setMixStyle(style: MixStyle) {
        engine.setMixStyle(style)
        recordLocalDecision(
            kind = "style",
            answer = style.label,
            reason = "Transition engine set to ${style.label}",
        )
    }

    fun mixNow(track: Track? = null) {
        viewModelScope.launch {
            val a = deckA.value
            val b = deckB.value
            val anythingPlaying = a.playing || b.playing

            if (!anythingPlaying && track == null) {
                val deckToPlay = when {
                    a.track != null -> DeckId.A
                    b.track != null -> DeckId.B
                    else -> DeckId.A
                }
                val alreadyLoaded = if (deckToPlay == DeckId.A) a.track else b.track
                val first = alreadyLoaded ?: pickNextQueueOrAiTrack(null)
                if (first == null) {
                    setStatus("Load or scan tracks before mixing")
                    return@launch
                }
                if (alreadyLoaded == null) engine.loadTrack(deckToPlay, first)
                markTrackPlayed(first.id)
                engine.setCrossfader(if (deckToPlay == DeckId.A) 0f else 1f)
                engine.play(deckToPlay)
                announceVoiceTransition(null, first, "intro")
                setStatus("Spinning ${first.title}")
                return@launch
            }

            val activeId = resolveActiveDeckId()
            val incomingId = if (activeId == DeckId.A) DeckId.B else DeckId.A
            val incomingLoaded = if (incomingId == DeckId.A) deckA.value.track else deckB.value.track
            val activeTrack = if (activeId == DeckId.A) deckA.value.track else deckB.value.track
            if (activeTrack != null) markTrackPlayed(activeTrack.id)

            val targetTrack = track
                ?: incomingLoaded?.takeIf {
                    it.id != activeTrack?.id && (engine.isPreloadedAsNext(incomingId) || it.id !in playedHistory)
                }
                ?: pickNextQueueOrAiTrack(activeTrack)

            if (targetTrack == null) {
                setStatus("Load or scan tracks before mixing")
                return@launch
            }

            if (targetTrack.id != incomingLoaded?.id) {
                engine.loadTrack(incomingId, targetTrack, asNextPreload = true)
            }
            markTrackPlayed(targetTrack.id)
            val chosenStyle = DjMath.pickSmartMixStyle(activeTrack, targetTrack, mixStyle.value)
            recordLocalDecision(
                kind = "transition",
                answer = "${chosenStyle.label} -> ${targetTrack.title}",
                reason = "Mixing Deck ${activeId.name} into Deck ${incomingId.name} (${targetTrack.camelot}, ${targetTrack.bpm.toInt()} BPM)",
            )
            engine.triggerTransition(activeId, incomingId, chosenStyle)
        }
    }

    fun addToQueue(track: Track, pinNext: Boolean = false) {
        val current = _orderQueue.value.toMutableList()
        val existingIdx = current.indexOfFirst { it.trackId == track.id }
        if (existingIdx >= 0) {
            val item = current.removeAt(existingIdx).copy(played = false)
            val insertIdx = current.indexOfFirst { !it.played }.let { if (it < 0) current.size else it }
            current.add(insertIdx, item)
            commitQueue(current.map { it.trackId }, current)
            setStatus("Pinned next in queue: ${track.title}")
            return
        }

        val newItem = OrderQueueItem(
            trackId = track.id,
            pos = current.size,
            energy = track.energy,
            played = false,
        )
        if (pinNext) {
            val insertIdx = current.indexOfFirst { !it.played }.let { if (it < 0) current.size else it }
            current.add(insertIdx, newItem)
        } else {
            current.add(newItem)
        }
        commitQueue(current.map { it.trackId }, current)
        setStatus(if (pinNext) "Pinned next: ${track.title}" else "Queued: ${track.title}")
    }

    fun moveQueueItemUp(trackId: Long) {
        val current = _orderQueue.value.sortedBy { it.pos }.toMutableList()
        val idx = current.indexOfFirst { it.trackId == trackId }
        if (idx <= 0) return
        val item = current.removeAt(idx)
        current.add(idx - 1, item)
        commitQueue(current.map { it.trackId }, current)
    }

    fun moveQueueItemDown(trackId: Long) {
        val current = _orderQueue.value.sortedBy { it.pos }.toMutableList()
        val idx = current.indexOfFirst { it.trackId == trackId }
        if (idx < 0 || idx >= current.lastIndex) return
        val item = current.removeAt(idx)
        current.add(idx + 1, item)
        commitQueue(current.map { it.trackId }, current)
    }

    fun pinQueueItemNext(trackId: Long) {
        val current = _orderQueue.value.sortedBy { it.pos }.toMutableList()
        val idx = current.indexOfFirst { it.trackId == trackId }
        if (idx < 0) return
        val item = current.removeAt(idx).copy(played = false)
        val firstUnplayed = current.indexOfFirst { !it.played }.let { if (it < 0) current.size else it }
        current.add(firstUnplayed, item)
        commitQueue(current.map { it.trackId }, current)
        val title = _tracks.value.firstOrNull { it.id == trackId }?.title ?: "Track"
        setStatus("Pinned next: $title")
    }

    fun removeQueueItem(trackId: Long) {
        val current = _orderQueue.value.sortedBy { it.pos }.filterNot { it.trackId == trackId }
        commitQueue(current.map { it.trackId }, current)
    }

    fun reoptimizeQueue() {
        val all = _tracks.value
        if (all.isEmpty()) return
        val byId = all.associateBy { it.id }
        val live = liveDeckState.value.track
        val existingQueue = _orderQueue.value.sortedBy { it.pos }

        val playedItems = existingQueue.filter { it.played }
        val playedIds = playedItems.map { it.trackId }.toSet()

        val pool = existingQueue
            .filter { !it.played }
            .mapNotNull { byId[it.trackId] }
            .ifEmpty { all.filter { it.id !in playedIds && it.id != live?.id } }
            .toMutableList()

        if (pool.isEmpty()) return

        val ordered = mutableListOf<Track>()
        var anchor = live
        val targetBias = when (vibe.value) {
            Vibe.WARM_UP -> 0.40f
            Vibe.BUILD -> 0.68f
            Vibe.PEAK -> 0.86f
            Vibe.COOL_DOWN -> 0.42f
            Vibe.AUTO -> (anchor?.energy ?: 0.55f) + 0.04f
        }

        while (pool.isNotEmpty()) {
            val stepIdx = ordered.size
            val desiredEnergy = when (vibe.value) {
                Vibe.BUILD -> (0.45f + stepIdx * 0.06f).coerceAtMost(0.92f)
                Vibe.COOL_DOWN -> (0.78f - stepIdx * 0.06f).coerceAtLeast(0.32f)
                Vibe.PEAK -> 0.86f
                Vibe.WARM_UP -> 0.42f
                Vibe.AUTO -> targetBias.coerceIn(0.38f, 0.88f)
            }
            val next = pool.minByOrNull { cand ->
                val keyCost = if (anchor != null) {
                    DjMath.camelotDistance(anchor.camelot, cand.camelot) * 0.42f
                } else 0f
                val bpmCost = if (anchor != null) {
                    DjMath.bpmDeltaRatio(cand.bpm, anchor.bpm) * 8f
                } else 0f
                val energyCost = abs(cand.energy - desiredEnergy) * 1.4f
                keyCost + bpmCost + energyCost
            } ?: break
            pool.remove(next)
            ordered += next
            anchor = next
        }

        val nextItems = playedItems + ordered.mapIndexed { idx, t ->
            OrderQueueItem(
                trackId = t.id,
                pos = playedItems.size + idx,
                energy = t.energy,
                played = false,
            )
        }
        commitQueue(nextItems.map { it.trackId }, nextItems)
        recordLocalDecision(
            kind = "order",
            answer = "${ordered.size} tracks (${vibe.value.label})",
            reason = "Re-optimized harmonic & BPM arc from ${live?.camelot ?: "crate"}",
        )
        setStatus("Re-optimized ${ordered.size} tracks for ${vibe.value.label}")
    }

    private fun commitQueue(ids: List<Long>, localItems: List<OrderQueueItem>) {
        val normalized = localItems.mapIndexed { idx, item -> item.copy(pos = idx) }
        _orderQueue.value = normalized
        viewModelScope.launch {
            val synced = repository.updateOrderQueue(ids)
            if (synced.isNotEmpty()) {
                _orderQueue.value = synced
            }
        }
    }

    private suspend fun preloadNextOnIdleDeck(targetDeck: DeckId, liveDeck: DeckId) {
        val targetState = if (targetDeck == DeckId.A) deckA.value else deckB.value
        val existing = targetState.track
        if (existing != null && !targetState.playing && existing.id !in playedHistory) {
            engine.markPreloadedAsNext(targetDeck, true)
            return
        }
        val liveTrack = (if (liveDeck == DeckId.A) deckA.value else deckB.value).track
        val nextTrack = pickNextQueueOrAiTrack(liveTrack) ?: return
        engine.loadTrack(targetDeck, nextTrack, asNextPreload = true)
        markTrackPlayed(nextTrack.id)
        recordLocalDecision(
            kind = "autodj",
            answer = "${nextTrack.artist} - ${nextTrack.title}",
            reason = "Preloaded next on Deck ${targetDeck.name} (${nextTrack.camelot}, ${nextTrack.bpm.toInt()} BPM)",
        )
    }

    private suspend fun performAutoNextMix(fromDeck: DeckId, toDeck: DeckId) {
        val fromTrack = (if (fromDeck == DeckId.A) deckA.value else deckB.value).track
        val toState = if (toDeck == DeckId.A) deckA.value else deckB.value
        val readyToUse = toState.track != null && engine.isPreloadedAsNext(toDeck)
        if (!readyToUse) {
            val picked = pickNextQueueOrAiTrack(fromTrack) ?: return
            engine.loadTrack(toDeck, picked, asNextPreload = true)
            markTrackPlayed(picked.id)
            recordLocalDecision(
                kind = "autodj",
                answer = "${picked.artist} - ${picked.title}",
                reason = "AutoDJ queued (${picked.camelot}, ${picked.bpm.toInt()} BPM) onto Deck ${toDeck.name}",
            )
        }
        val chosenTrack = (if (toDeck == DeckId.A) deckA.value else deckB.value).track ?: return
        val style = DjMath.pickSmartMixStyle(fromTrack, chosenTrack, mixStyle.value)
        engine.triggerTransition(fromDeck, toDeck, style)
    }

    private suspend fun pickNextQueueOrAiTrack(currentTrack: Track?): Track? {
        val all = _tracks.value
        if (all.isEmpty()) return null
        val byId = all.associateBy { it.id }
        val loadedIds = setOfNotNull(deckA.value.track?.id, deckB.value.track?.id)

        val queuedNext = _orderQueue.value
            .sortedBy { it.pos }
            .firstOrNull { !it.played && it.trackId !in loadedIds && byId.containsKey(it.trackId) }
            ?.let { byId[it.trackId] }
        if (queuedNext != null) return queuedNext

        val historySet = playedHistory.toSet()
        val excludeIds = (loadedIds + historySet).toList()
        val pick = repository.fetchNextTrack(
            currentId = currentTrack?.id,
            history = playedHistory.toList(),
            vibe = vibe.value,
            exclude = excludeIds,
        )
        if (pick != null) {
            val pickedTrack = byId[pick.trackId]
            if (pickedTrack != null && pickedTrack.id !in historySet && pickedTrack.id != currentTrack?.id) {
                recordLocalDecision(
                    kind = pick.source,
                    answer = "${pickedTrack.artist} - ${pickedTrack.title}",
                    reason = pick.reason.ifBlank { "Selected for ${pick.phase}" },
                )
                return pickedTrack
            }
        }

        // Desktop-style standalone AI picker: harmonic + BPM + vibe energy score, never looping same pair
        var candidates = all.filter { it.id != currentTrack?.id && it.id !in historySet }
        if (candidates.isEmpty()) {
            // Whole library spun! Reset history except currently playing track so set flows forever cleanly
            playedHistory.clear()
            if (currentTrack != null) playedHistory.addLast(currentTrack.id)
            candidates = all.filter { it.id != currentTrack?.id }
        }
        if (candidates.isEmpty()) return all.firstOrNull()

        val desiredEnergy = when (vibe.value) {
            Vibe.WARM_UP -> 0.42f
            Vibe.BUILD -> 0.65f
            Vibe.PEAK -> 0.85f
            Vibe.COOL_DOWN -> 0.44f
            Vibe.AUTO -> ((currentTrack?.energy ?: 0.60f) + 0.03f).coerceIn(0.42f, 0.85f)
        }
        val chosen = candidates.minByOrNull { cand ->
            val keyCost = if (currentTrack != null) DjMath.camelotDistance(currentTrack.camelot, cand.camelot) * 0.45f else 0f
            val bpmCost = if (currentTrack != null) DjMath.bpmDeltaRatio(cand.bpm, currentTrack.bpm) * 8.5f else 0f
            val energyCost = abs(cand.energy - desiredEnergy) * 1.4f
            val unplayedBonus = if (cand.id in loadedIds) 0.6f else 0f
            keyCost + bpmCost + energyCost + unplayedBonus
        } ?: candidates.first()

        recordLocalDecision(
            kind = "smart_ai",
            answer = "${chosen.artist} - ${chosen.title}",
            reason = "Harmonic/BPM match (${chosen.camelot}, ${chosen.bpm.toInt()} BPM)",
        )
        return chosen
    }

    private fun markTrackPlayed(trackId: Long) {
        if (playedHistory.lastOrNull() != trackId) {
            playedHistory.remove(trackId)
            playedHistory.addLast(trackId)
            while (playedHistory.size > 40) playedHistory.removeFirst()
        }
        _orderQueue.update { list ->
            list.map { if (it.trackId == trackId) it.copy(played = true) else it }
        }
    }

    private fun resolveActiveDeckId(): DeckId {
        val aPlay = deckA.value.playing
        val bPlay = deckB.value.playing
        return when {
            aPlay && !bPlay -> DeckId.A
            bPlay && !aPlay -> DeckId.B
            aPlay && bPlay -> if (crossfader.value <= 0.5f) DeckId.A else DeckId.B
            else -> liveDeckId.value ?: if (deckA.value.track != null) DeckId.A else DeckId.B
        }
    }

    private fun resolveLiveDeckState(
        a: DeckState,
        b: DeckState,
        live: DeckId?,
        xfade: Float,
    ): DeckState {
        return when {
            a.playing && !b.playing -> a
            b.playing && !a.playing -> b
            a.playing && b.playing -> if (xfade <= 0.5f) a else b
            live == DeckId.B -> b
            live == DeckId.A -> a
            a.track != null -> a
            b.track != null -> b
            else -> a
        }
    }

    private fun mergeLibraries(remote: List<Track>, local: List<Track>): List<Track> {
        if (remote.isEmpty()) return local
        if (local.isEmpty()) return remote
        val seenKeys = remote.map { "${it.artist.lowercase()}|${it.title.lowercase()}" }.toMutableSet()
        val seenIds = remote.map { it.id }.toMutableSet()
        val out = remote.toMutableList()
        for (item in local) {
            val key = "${item.artist.lowercase()}|${item.title.lowercase()}"
            if (key in seenKeys) continue
            seenKeys += key
            val safeId = if (item.id in seenIds) -kotlin.math.abs(item.id) - 1L else item.id
            seenIds += safeId
            out += if (safeId == item.id) item else item.copy(id = safeId)
        }
        return out
    }

    private fun buildInitialQueue(tracks: List<Track>): List<OrderQueueItem> {
        val preferred = tracks.filter { !it.title.startsWith("AUD-", ignoreCase = true) }
        val chosen = if (preferred.isNotEmpty()) preferred else tracks
        return chosen.take(12).mapIndexed { idx, t ->
            OrderQueueItem(trackId = t.id, pos = idx, energy = t.energy, played = false)
        }
    }

    private fun recordLocalDecision(kind: String, answer: String, reason: String) {
        val fmt = SimpleDateFormat("HH:mm:ss", Locale.US)
        val entry = AiDecision(
            id = localDecisionSeq--,
            kind = kind,
            answer = answer,
            reason = reason,
            ts = fmt.format(Date()),
        )
        _aiDecisions.update { prev -> (listOf(entry) + prev).take(40) }
    }

    override fun onCleared() {
        engine.release()
        super.onCleared()
    }

    companion object {
        const val DEFAULT_SERVER_DISPLAY_URL = NqDjRepository.DEFAULT_BASE_URL
    }
}
