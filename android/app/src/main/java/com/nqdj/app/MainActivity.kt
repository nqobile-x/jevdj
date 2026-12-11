package com.nqdj.app

import android.Manifest
import android.graphics.Color as AndroidColor
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Album
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.LibraryMusic
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.nqdj.app.model.DeckId
import com.nqdj.app.model.DeckState
import com.nqdj.app.model.VuLevels
import com.nqdj.app.ui.autodj.AutoDjScreen
import com.nqdj.app.ui.components.VuMeterBar
import com.nqdj.app.ui.decks.DeckScreen
import com.nqdj.app.ui.library.LibraryScreen
import com.nqdj.app.ui.mixer.MixerScreen
import com.nqdj.app.ui.theme.NqColors
import com.nqdj.app.ui.theme.NqDjTheme
import com.nqdj.app.ui.theme.NqTextStyles
import com.nqdj.app.ui.theme.deckAccentColor
import com.nqdj.app.vm.DjViewModel
import kotlinx.coroutines.delay
import java.util.Locale

private enum class NqTab(val label: String, val icon: ImageVector) {
    DECKS("DECKS", Icons.Rounded.Album),
    MIXER("MIXER", Icons.Rounded.Tune),
    CRATES("CRATES", Icons.Rounded.LibraryMusic),
    AUTO_DJ("AUTO DJ", Icons.Rounded.AutoAwesome),
}

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(AndroidColor.parseColor("#07090D")),
            navigationBarStyle = SystemBarStyle.dark(AndroidColor.parseColor("#0D1117")),
        )

        setContent {
            NqDjTheme {
                NqDjAppRoot()
            }
        }
    }
}

@Composable
private fun NqDjAppRoot(
    viewModel: DjViewModel = viewModel(),
) {
    val deckA by viewModel.deckA.collectAsStateWithLifecycle()
    val deckB by viewModel.deckB.collectAsStateWithLifecycle()
    val crossfader by viewModel.crossfader.collectAsStateWithLifecycle()
    val masterVolume by viewModel.masterVolume.collectAsStateWithLifecycle()
    val vuLevels by viewModel.vuLevels.collectAsStateWithLifecycle()
    val masterBpm by viewModel.masterBpm.collectAsStateWithLifecycle()
    val liveDeckState by viewModel.liveDeckState.collectAsStateWithLifecycle()

    val filteredTracks by viewModel.filteredTracks.collectAsStateWithLifecycle()
    val smartCrates by viewModel.smartCrates.collectAsStateWithLifecycle()
    val selectedCrate by viewModel.selectedCrate.collectAsStateWithLifecycle()
    val searchQuery by viewModel.searchQuery.collectAsStateWithLifecycle()
    val serverUrl by viewModel.serverUrl.collectAsStateWithLifecycle()
    val serverOnline by viewModel.serverOnline.collectAsStateWithLifecycle()
    val isSyncing by viewModel.isSyncing.collectAsStateWithLifecycle()
    val hasAudioPermission by viewModel.hasAudioPermission.collectAsStateWithLifecycle()

    val autoDjEnabled by viewModel.autoDjEnabled.collectAsStateWithLifecycle()
    val vibe by viewModel.vibe.collectAsStateWithLifecycle()
    val mixStyle by viewModel.mixStyle.collectAsStateWithLifecycle()
    val transitionProgress by viewModel.autoTransitionProgress.collectAsStateWithLifecycle()
    val queuedTracks by viewModel.queuedTracks.collectAsStateWithLifecycle()
    val aiDecisions by viewModel.aiDecisions.collectAsStateWithLifecycle()
    val statusMessage by viewModel.statusMessage.collectAsStateWithLifecycle()

    val avatarState by viewModel.avatarState.collectAsStateWithLifecycle()
    val librarySourceTab by viewModel.librarySourceTab.collectAsStateWithLifecycle()
    val streamQuery by viewModel.streamQuery.collectAsStateWithLifecycle()
    val streamResults by viewModel.streamResults.collectAsStateWithLifecycle()
    val isSearchingStreams by viewModel.isSearchingStreams.collectAsStateWithLifecycle()
    val addingStreamId by viewModel.addingStreamId.collectAsStateWithLifecycle()
    val streamStatusMessage by viewModel.streamStatusMessage.collectAsStateWithLifecycle()
    val ytMusicWebMode by viewModel.ytMusicWebMode.collectAsStateWithLifecycle()
    val autoSendWebToDecks by viewModel.autoSendWebToDecks.collectAsStateWithLifecycle()

    val groqApiKey by viewModel.groqApiKey.collectAsStateWithLifecycle()
    val jevApiKey by viewModel.jevApiKey.collectAsStateWithLifecycle()
    val listenerName by viewModel.listenerName.collectAsStateWithLifecycle()
    val aiReady = serverOnline || viewModel.aiKeysReady || groqApiKey.isNotBlank() || jevApiKey.isNotBlank()

    var currentTab by rememberSaveable { mutableStateOf(NqTab.DECKS) }
    var selectedDeckId by rememberSaveable { mutableStateOf(DeckId.A) }
    var permissionBannerDismissed by rememberSaveable { mutableStateOf(false) }

    val audioPermission = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
        Manifest.permission.READ_MEDIA_AUDIO
    } else {
        Manifest.permission.READ_EXTERNAL_STORAGE
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission(),
    ) { granted ->
        viewModel.onAudioPermissionResult(granted)
    }

    LaunchedEffect(statusMessage) {
        if (statusMessage != null) {
            delay(2600L)
            viewModel.clearStatusMessage()
        }
    }

    Scaffold(
        modifier = Modifier
            .fillMaxSize()
            .background(NqColors.ObsidianBg),
        containerColor = NqColors.ObsidianBg,
        contentWindowInsets = WindowInsets(0, 0, 0, 0),
        bottomBar = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(NqColors.ObsidianBg),
            ) {
                AnimatedVisibility(visible = currentTab != NqTab.DECKS) {
                    NowPlayingMiniBar(
                        liveDeck = liveDeckState,
                        masterBpm = masterBpm,
                        vuLevels = vuLevels,
                        autoDjEnabled = autoDjEnabled,
                        onTogglePlay = { viewModel.togglePlay(liveDeckState.id) },
                        onOpenDecks = {
                            selectedDeckId = liveDeckState.id
                            currentTab = NqTab.DECKS
                        },
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 10.dp, vertical = 6.dp),
                    )
                }

                NavigationBar(
                    containerColor = NqColors.Surface,
                    contentColor = NqColors.TextPrimary,
                    tonalElevation = 0.dp,
                    modifier = Modifier
                        .border(1.dp, NqColors.BorderSubtle)
                        .navigationBarsPadding(),
                ) {
                    NqTab.entries.forEach { tab ->
                        val selected = currentTab == tab
                        val activeColor = when (tab) {
                            NqTab.DECKS -> NqColors.DeckAAmber
                            NqTab.MIXER -> NqColors.DeckBCyan
                            NqTab.CRATES -> NqColors.Purple
                            NqTab.AUTO_DJ -> NqColors.NeonGreen
                        }
                        NavigationBarItem(
                            selected = selected,
                            onClick = { currentTab = tab },
                            icon = {
                                Icon(
                                    imageVector = tab.icon,
                                    contentDescription = tab.label,
                                    modifier = Modifier.size(21.dp),
                                )
                            },
                            label = {
                                Text(
                                    text = tab.label,
                                    style = NqTextStyles.HardwareLabel.copy(fontSize = 9.sp),
                                    maxLines = 1,
                                )
                            },
                            colors = NavigationBarItemDefaults.colors(
                                selectedIconColor = activeColor,
                                selectedTextColor = activeColor,
                                indicatorColor = activeColor.copy(alpha = 0.16f),
                                unselectedIconColor = NqColors.TextMuted,
                                unselectedTextColor = NqColors.TextMuted,
                            ),
                        )
                    }
                }
            }
        },
    ) { innerPadding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .statusBarsPadding()
                .padding(innerPadding),
        ) {
            Column(modifier = Modifier.fillMaxSize()) {
                AnimatedVisibility(visible = !hasAudioPermission && !permissionBannerDismissed) {
                    AudioPermissionBanner(
                        onAllowClick = { permissionLauncher.launch(audioPermission) },
                        onDismissClick = { permissionBannerDismissed = true },
                    )
                }

                Box(modifier = Modifier.weight(1f)) {
                    when (currentTab) {
                        NqTab.DECKS -> {
                            DeckScreen(
                                deckA = deckA,
                                deckB = deckB,
                                vuLevels = vuLevels,
                                onTogglePlay = viewModel::togglePlay,
                                onCue = viewModel::cue,
                                onSync = viewModel::sync,
                                onSeek = viewModel::seek,
                                onNudge = viewModel::nudge,
                                onRateChange = viewModel::setRate,
                                onToggleAutoPitch = viewModel::setAutoPitch,
                                onToggleLoop = viewModel::toggleLoop,
                                onToggleSlip = viewModel::toggleSlip,
                                onRollHold = { deckId, beats, active ->
                                    viewModel.setFxRoll(deckId, active, beats)
                                },
                                onTriggerHotCue = { deckId, index ->
                                    viewModel.triggerHotCue(deckId, index, setMode = false)
                                },
                                onClearHotCue = viewModel::clearHotCue,
                                onStemSelect = viewModel::setStemMode,
                                selectedDeckId = selectedDeckId,
                                onSelectDeck = { selectedDeckId = it },
                                avatarState = avatarState,
                                masterBpm = masterBpm,
                                crossfader = crossfader,
                                autoDjEnabled = autoDjEnabled,
                                onToggleAutoDj = { viewModel.setAutoDjEnabled(!autoDjEnabled) },
                                onOpenAutoDj = { currentTab = NqTab.AUTO_DJ },
                            )
                        }

                        NqTab.MIXER -> {
                            MixerScreen(
                                deckA = deckA,
                                deckB = deckB,
                                crossfader = crossfader,
                                masterVolume = masterVolume,
                                vuLevels = vuLevels,
                                onGainChange = viewModel::setGain,
                                onEqChange = viewModel::updateEq,
                                onFilterChange = viewModel::setFilter,
                                onVolumeChange = viewModel::setChannelVolume,
                                onCrossfaderChange = viewModel::setCrossfader,
                                onMasterVolumeChange = viewModel::setMasterVolume,
                                onToggleFxEcho = viewModel::setFxEcho,
                                onToggleFxFreeze = viewModel::setFxFreeze,
                                onToggleFxWash = viewModel::setFxWash,
                                onToggleFxSweep = viewModel::setFxSweep,
                                onFxRollHold = { deckId, active ->
                                    viewModel.setFxRoll(deckId, active)
                                },
                                onTriggerBrake = { deckId ->
                                    viewModel.triggerBrake(deckId)
                                },
                                onTriggerSampler = viewModel::triggerSamplerPad,
                            )
                        }

                        NqTab.CRATES -> {
                            LibraryScreen(
                                tracks = filteredTracks,
                                smartCrates = smartCrates,
                                selectedCrate = selectedCrate,
                                searchQuery = searchQuery,
                                serverUrl = serverUrl,
                                serverOnline = serverOnline,
                                isSyncing = isSyncing,
                                liveTrack = liveDeckState.track,
                                deckATrackId = deckA.track?.id,
                                deckBTrackId = deckB.track?.id,
                                queuedTrackIds = queuedTracks.map { it.track.id }.toSet(),
                                hasAudioPermission = hasAudioPermission,
                                onSearchChange = viewModel::updateSearchQuery,
                                onSelectCrate = viewModel::selectSmartCrate,
                                onLoadDeck = { deckId, track ->
                                    viewModel.loadTrack(deckId, track)
                                    selectedDeckId = deckId
                                },
                                onAddToQueue = { track ->
                                    viewModel.addToQueue(track, pinNext = false)
                                },
                                onUpdateServerUrl = viewModel::updateServerUrl,
                                onRescanAudio = viewModel::rescanLocalAudio,
                                onRequestAudioPermission = {
                                    permissionLauncher.launch(audioPermission)
                                },
                                librarySourceTab = librarySourceTab,
                                streamQuery = streamQuery,
                                streamResults = streamResults,
                                isSearchingStreams = isSearchingStreams,
                                addingStreamId = addingStreamId,
                                streamStatusMessage = streamStatusMessage,
                                onSelectSourceTab = { tab ->
                                    viewModel.setLibrarySourceTab(tab)
                                    if (tab.equals("YOUTUBE", ignoreCase = true) && streamResults.isEmpty()) {
                                        viewModel.loadAudiusTrending(null)
                                    }
                                },
                                onStreamQueryChange = viewModel::updateStreamQuery,
                                onSearchYouTube = viewModel::searchYouTube,
                                onLoadYouTubeToDeck = { item, deckId ->
                                    viewModel.loadYouTubeToDeck(item, deckId)
                                    selectedDeckId = deckId
                                },
                                onQueueYouTubeTrack = viewModel::queueYouTubeTrack,
                                onStartYouTubeRadio = viewModel::startYouTubeRadio,
                                aiReady = aiReady,
                                groqKey = groqApiKey,
                                jevKey = jevApiKey,
                                listenerName = listenerName,
                                onSaveAiSettings = viewModel::updateAiSettings,
                                onBrowseAudius = viewModel::loadAudiusTrending,
                                ytMusicWebMode = ytMusicWebMode,
                                autoSendWebToDecks = autoSendWebToDecks,
                                onToggleYtMusicWebMode = viewModel::setYtMusicWebMode,
                                onToggleAutoSendWebToDecks = viewModel::setAutoSendWebToDecks,
                                onSendWebTrackToDeck = { vid, title, url, deck ->
                                    viewModel.sendCapturedWebTrack(vid, title, url, deck)
                                    if (deck != null) selectedDeckId = deck
                                },
                                onQueueWebTrack = viewModel::queueCapturedWebTrack,
                            )
                        }

                        NqTab.AUTO_DJ -> {
                            AutoDjScreen(
                                autoDjEnabled = autoDjEnabled,
                                vibe = vibe,
                                mixStyle = mixStyle,
                                transitionProgress = transitionProgress,
                                deckA = deckA,
                                deckB = deckB,
                                queuedTracks = queuedTracks,
                                aiDecisions = aiDecisions,
                                serverOnline = serverOnline,
                                onToggleAutoDj = viewModel::setAutoDjEnabled,
                                onSelectVibe = viewModel::setVibe,
                                onSelectMixStyle = viewModel::setMixStyle,
                                onMixNow = viewModel::mixNow,
                                onMoveUp = viewModel::moveQueueItemUp,
                                onMoveDown = viewModel::moveQueueItemDown,
                                onPinNext = viewModel::pinQueueItemNext,
                                onRemoveFromQueue = viewModel::removeQueueItem,
                                onReoptimizeQueue = viewModel::reoptimizeQueue,
                                avatarState = avatarState,
                                masterBpm = masterBpm,
                                crossfader = crossfader,
                                vuLevels = vuLevels,
                                onAskDj = viewModel::askNqDj,
                            )
                        }
                    }
                }
            }

            // Transient status toast pill
            AnimatedVisibility(
                visible = statusMessage != null,
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .padding(top = 8.dp, start = 16.dp, end = 16.dp),
            ) {
                statusMessage?.let { msg ->
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(20.dp))
                            .background(NqColors.SurfaceOverlay.copy(alpha = 0.96f))
                            .border(1.dp, NqColors.DeckBCyan.copy(alpha = 0.6f), RoundedCornerShape(20.dp))
                            .padding(horizontal = 14.dp, vertical = 7.dp),
                    ) {
                        Text(
                            text = msg,
                            style = NqTextStyles.MonoReadout,
                            color = NqColors.TextPrimary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun AudioPermissionBanner(
    onAllowClick: () -> Unit,
    onDismissClick: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 10.dp, vertical = 6.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(NqColors.SurfaceElevated)
            .border(1.dp, NqColors.DeckAAmber.copy(alpha = 0.55f), RoundedCornerShape(10.dp))
            .padding(horizontal = 10.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Icon(
            imageVector = Icons.Rounded.FolderOpen,
            contentDescription = null,
            tint = NqColors.DeckAAmber,
            modifier = Modifier.size(18.dp),
        )
        Text(
            text = "Grant audio permission to spin tracks from this device",
            style = NqTextStyles.MonoReadout,
            color = NqColors.TextPrimary,
            modifier = Modifier.weight(1f),
        )
        Button(
            onClick = onAllowClick,
            colors = ButtonDefaults.buttonColors(
                containerColor = NqColors.DeckAAmber,
                contentColor = NqColors.ObsidianBg,
            ),
            shape = RoundedCornerShape(8.dp),
            modifier = Modifier.height(30.dp),
        ) {
            Text("ALLOW", style = NqTextStyles.HardwareLabel)
        }
        IconButton(
            onClick = onDismissClick,
            modifier = Modifier.size(24.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.Close,
                contentDescription = "Dismiss",
                tint = NqColors.TextMuted,
                modifier = Modifier.size(16.dp),
            )
        }
    }
}

@Composable
private fun NowPlayingMiniBar(
    liveDeck: DeckState,
    masterBpm: Float,
    vuLevels: VuLevels,
    autoDjEnabled: Boolean,
    onTogglePlay: () -> Unit,
    onOpenDecks: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val accent = deckAccentColor(liveDeck.id)
    val track = liveDeck.track

    Row(
        modifier = modifier
            .clip(RoundedCornerShape(12.dp))
            .background(NqColors.SurfaceElevated)
            .border(
                width = 1.dp,
                color = if (liveDeck.playing) accent.copy(alpha = 0.65f) else NqColors.BorderStrong,
                shape = RoundedCornerShape(12.dp),
            )
            .clickable(onClick = onOpenDecks)
            .padding(horizontal = 10.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        // Live Deck badge
        Box(
            modifier = Modifier
                .size(28.dp)
                .clip(RoundedCornerShape(7.dp))
                .background(accent.copy(alpha = 0.20f))
                .border(1.dp, accent, RoundedCornerShape(7.dp)),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = liveDeck.id.name,
                style = NqTextStyles.PadLabel,
                color = accent,
            )
        }

        // Track title + artist + auto badge
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = track?.title ?: "No Track Loaded",
                style = NqTextStyles.PadLabel.copy(fontSize = 12.sp, fontWeight = FontWeight.Bold),
                color = NqColors.TextPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(
                    text = track?.artist ?: "Load from Crates",
                    style = NqTextStyles.MonoReadout.copy(fontSize = 10.sp),
                    color = NqColors.TextSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
                if (autoDjEnabled) {
                    Text(
                        text = "AUTO",
                        style = NqTextStyles.HardwareLabel.copy(fontSize = 9.sp),
                        color = NqColors.NeonGreen,
                    )
                }
            }
        }

        // Master BPM + Horizontal VU
        Column(
            horizontalAlignment = Alignment.End,
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Text(
                text = String.format(Locale.US, "%.1f BPM", masterBpm),
                style = NqTextStyles.MonoReadout.copy(fontWeight = FontWeight.Bold),
                color = accent,
            )
            VuMeterBar(
                level = vuLevels.peak,
                vertical = false,
                segmentCount = 10,
                clip = vuLevels.clip,
                modifier = Modifier
                    .width(64.dp)
                    .height(6.dp),
            )
        }

        // Quick Play/Pause
        Box(
            modifier = Modifier
                .size(32.dp)
                .clip(CircleShape)
                .background(if (liveDeck.playing) accent else NqColors.SurfaceOverlay)
                .border(1.dp, accent, CircleShape)
                .clickable(enabled = track != null, onClick = onTogglePlay),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = if (liveDeck.playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                contentDescription = if (liveDeck.playing) "Pause" else "Play",
                tint = if (liveDeck.playing) NqColors.ObsidianBg else accent,
                modifier = Modifier.size(18.dp),
            )
        }
    }
}
