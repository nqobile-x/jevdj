package com.nqdj.app.ui.library

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.TrendingUp
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.CloudDone
import androidx.compose.material.icons.rounded.CloudOff
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.LibraryMusic
import androidx.compose.material.icons.rounded.Language
import androidx.compose.material.icons.rounded.PlayCircle
import androidx.compose.material.icons.rounded.Radio
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.nqdj.app.model.DeckId
import com.nqdj.app.model.DjMath
import com.nqdj.app.model.SmartCrateSummary
import com.nqdj.app.model.StreamResult
import com.nqdj.app.model.Track
import com.nqdj.app.ui.theme.NqColors
import com.nqdj.app.ui.theme.NqTextStyles
import java.util.Locale
import kotlin.math.roundToInt

@Composable
fun LibraryScreen(
    tracks: List<Track>,
    smartCrates: List<SmartCrateSummary>,
    selectedCrate: String,
    searchQuery: String,
    serverUrl: String,
    serverOnline: Boolean,
    isSyncing: Boolean,
    liveTrack: Track?,
    deckATrackId: Long?,
    deckBTrackId: Long?,
    queuedTrackIds: Set<Long>,
    hasAudioPermission: Boolean,
    onSearchChange: (String) -> Unit,
    onSelectCrate: (String) -> Unit,
    onLoadDeck: (DeckId, Track) -> Unit,
    onAddToQueue: (Track) -> Unit,
    onUpdateServerUrl: (String) -> Unit,
    onRescanAudio: () -> Unit,
    onRequestAudioPermission: () -> Unit,
    modifier: Modifier = Modifier,
    librarySourceTab: String = "CRATES",
    streamQuery: String = "",
    streamResults: List<StreamResult> = emptyList(),
    isSearchingStreams: Boolean = false,
    addingStreamId: String? = null,
    streamStatusMessage: String? = null,
    onSelectSourceTab: (String) -> Unit = {},
    onStreamQueryChange: (String) -> Unit = {},
    onSearchYouTube: (String) -> Unit = {},
    onLoadYouTubeToDeck: (StreamResult, DeckId) -> Unit = { _, _ -> },
    onQueueYouTubeTrack: (StreamResult) -> Unit = {},
    onStartYouTubeRadio: (String) -> Unit = {},
    aiReady: Boolean = true,
    groqKey: String = "",
    jevKey: String = "",
    listenerName: String = "NQ",
    onSaveAiSettings: (String, String, String) -> Unit = { _, _, _ -> },
    onBrowseAudius: (String?) -> Unit = {},
    ytMusicWebMode: Boolean = false,
    autoSendWebToDecks: Boolean = true,
    onToggleYtMusicWebMode: (Boolean) -> Unit = {},
    onToggleAutoSendWebToDecks: (Boolean) -> Unit = {},
    onSendWebTrackToDeck: (String, String, String?, DeckId?) -> Unit = { _, _, _, _ -> },
    onQueueWebTrack: (String, String, String?) -> Unit = { _, _, _ -> },
) {
    var showServerDialog by remember { mutableStateOf(false) }
    val isYouTubeMode = librarySourceTab.equals("YOUTUBE", ignoreCase = true)

    Column(
        modifier = modifier
            .fillMaxSize()
            .background(NqColors.ObsidianBg)
            .padding(horizontal = 10.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        // Sleek 2-pill source mode bar (CRATES vs YT MUSIC) + Standalone AI / Server Link Pill
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            SourceModePillBar(
                isYouTubeMode = isYouTubeMode,
                onSelectTab = onSelectSourceTab,
                modifier = Modifier.weight(1f),
            )

            ServerLinkPill(
                online = serverOnline,
                aiReady = aiReady,
                isSyncing = isSyncing,
                onClick = { showServerDialog = true },
            )
        }

        if (isYouTubeMode) {
            YouTubeStreamSection(
                streamQuery = streamQuery,
                streamResults = streamResults,
                isSearchingStreams = isSearchingStreams,
                addingStreamId = addingStreamId,
                streamStatusMessage = streamStatusMessage,
                serverOnline = serverOnline,
                aiReady = aiReady,
                ytMusicWebMode = ytMusicWebMode,
                autoSendWebToDecks = autoSendWebToDecks,
                onToggleYtMusicWebMode = onToggleYtMusicWebMode,
                onToggleAutoSendWebToDecks = onToggleAutoSendWebToDecks,
                onSendWebTrackToDeck = onSendWebTrackToDeck,
                onQueueWebTrack = onQueueWebTrack,
                onQueryChange = onStreamQueryChange,
                onSearch = onSearchYouTube,
                onLoadToDeck = onLoadYouTubeToDeck,
                onQueueTrack = onQueueYouTubeTrack,
                onStartRadio = onStartYouTubeRadio,
                onBrowseAudius = onBrowseAudius,
                onOpenServerDialog = { showServerDialog = true },
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
            )
        } else {
            // Crates Search Bar
            CrateSearchField(
                query = searchQuery,
                onQueryChange = onSearchChange,
                modifier = Modifier.fillMaxWidth(),
            )

            // Smart Crates Chip Strip
            LazyRow(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                contentPadding = PaddingValues(vertical = 2.dp),
            ) {
                items(smartCrates, key = { it.id }) { crate ->
                    val selected = selectedCrate.equals(crate.id, ignoreCase = true)
                    val isHarmonic = crate.id == "HARMONIC"
                    val accent = when {
                        isHarmonic -> NqColors.NeonGreen
                        crate.id == "PEAK" -> NqColors.HotPink
                        crate.id == "GROOVE" -> NqColors.DeckAAmber
                        crate.id == "WARMUP" -> NqColors.DeckBCyan
                        else -> NqColors.Purple
                    }
                    SmartCrateChip(
                        crate = crate,
                        selected = selected,
                        accent = accent,
                        onClick = { onSelectCrate(crate.id) },
                    )
                }
            }

            // Live harmonic reference bar
            if (liveTrack != null) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .background(NqColors.Surface)
                        .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(8.dp))
                        .padding(horizontal = 10.dp, vertical = 5.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "LIVE REF: ${liveTrack.title}",
                        style = NqTextStyles.HardwareLabel,
                        color = NqColors.TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Text(
                        text = "${liveTrack.camelot} · ${liveTrack.bpm.roundToInt()} BPM",
                        style = NqTextStyles.MonoReadout,
                        color = NqColors.NeonGreen,
                    )
                }
            }

            // Track list or empty state
            if (tracks.isEmpty()) {
                LibraryEmptyState(
                    hasAudioPermission = hasAudioPermission,
                    isSyncing = isSyncing,
                    onOpenServerDialog = { showServerDialog = true },
                    onRescanAudio = onRescanAudio,
                    onRequestAudioPermission = onRequestAudioPermission,
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth(),
                )
            } else {
                LazyColumn(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(7.dp),
                    contentPadding = PaddingValues(bottom = 8.dp),
                ) {
                    items(tracks, key = { it.id }) { track ->
                        val isHarmonic = liveTrack != null && liveTrack.id != track.id &&
                            DjMath.isHarmonicMatch(track, liveTrack.camelot, liveTrack.bpm)
                        val isKeyCompatible = liveTrack != null && liveTrack.id != track.id &&
                            DjMath.isCamelotCompatible(track.camelot, liveTrack.camelot)

                        TrackCrateCard(
                            track = track,
                            isHarmonicMatch = isHarmonic || isKeyCompatible,
                            loadedOnA = deckATrackId == track.id,
                            loadedOnB = deckBTrackId == track.id,
                            inQueue = track.id in queuedTrackIds,
                            onLoadA = { onLoadDeck(DeckId.A, track) },
                            onLoadB = { onLoadDeck(DeckId.B, track) },
                            onAddQueue = { onAddToQueue(track) },
                        )
                    }
                }
            }
        }
    }

    if (showServerDialog) {
        ServerConnectionDialog(
            currentUrl = serverUrl,
            online = serverOnline,
            aiReady = aiReady,
            groqKey = groqKey,
            jevKey = jevKey,
            listenerName = listenerName,
            isSyncing = isSyncing,
            onDismiss = { showServerDialog = false },
            onSaveAndSync = { newUrl ->
                onUpdateServerUrl(newUrl)
                showServerDialog = false
            },
            onSaveAiSettings = { newGroq, newJev, newName ->
                onSaveAiSettings(newGroq, newJev, newName)
            },
            onRescanPhone = {
                onRescanAudio()
                showServerDialog = false
            },
        )
    }
}

@Composable
private fun CrateSearchField(
    query: String,
    onQueryChange: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier
            .height(42.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(10.dp))
            .padding(horizontal = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            imageVector = Icons.Rounded.Search,
            contentDescription = "Search crates",
            tint = NqColors.TextMuted,
            modifier = Modifier.size(18.dp),
        )
        Spacer(modifier = Modifier.width(8.dp))
        Box(modifier = Modifier.weight(1f)) {
            if (query.isEmpty()) {
                Text(
                    text = "Search artist, title, BPM, key...",
                    style = NqTextStyles.MonoReadout,
                    color = NqColors.TextMuted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            BasicTextField(
                value = query,
                onValueChange = onQueryChange,
                singleLine = true,
                textStyle = NqTextStyles.MonoTime.copy(color = NqColors.TextPrimary),
                cursorBrush = SolidColor(NqColors.DeckBCyan),
                modifier = Modifier.fillMaxWidth(),
            )
        }
        if (query.isNotEmpty()) {
            IconButton(
                onClick = { onQueryChange("") },
                modifier = Modifier.size(26.dp),
            ) {
                Icon(
                    imageVector = Icons.Rounded.Close,
                    contentDescription = "Clear search",
                    tint = NqColors.TextSecondary,
                    modifier = Modifier.size(16.dp),
                )
            }
        }
    }
}

@Composable
private fun ServerLinkPill(
    online: Boolean,
    aiReady: Boolean,
    isSyncing: Boolean,
    onClick: () -> Unit,
) {
    val active = online || aiReady
    val statusColor = when {
        online -> NqColors.NeonGreen
        aiReady -> NqColors.NeonGreen
        else -> NqColors.DeckAAmber
    }
    val topLabel = when {
        online -> "PC + AI"
        aiReady -> "STANDALONE"
        else -> "OFFLINE"
    }
    val subLabel = when {
        online -> "ONLINE"
        aiReady -> "AI READY"
        else -> "SET KEYS"
    }
    Row(
        modifier = Modifier
            .height(42.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(NqColors.SurfaceElevated)
            .border(1.dp, statusColor.copy(alpha = 0.5f), RoundedCornerShape(10.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        if (isSyncing) {
            CircularProgressIndicator(
                modifier = Modifier.size(13.dp),
                strokeWidth = 2.dp,
                color = statusColor,
            )
        } else {
            Icon(
                imageVector = when {
                    online -> Icons.Rounded.CloudDone
                    aiReady -> Icons.Rounded.AutoAwesome
                    else -> Icons.Rounded.CloudOff
                },
                contentDescription = null,
                tint = statusColor,
                modifier = Modifier.size(15.dp),
            )
        }
        Column {
            Text(
                text = topLabel,
                style = NqTextStyles.HardwareLabel,
                color = statusColor,
            )
            Text(
                text = subLabel,
                style = NqTextStyles.MonoReadout.copy(fontSize = 9.sp),
                color = NqColors.TextSecondary,
            )
        }
    }
}

@Composable
private fun SmartCrateChip(
    crate: SmartCrateSummary,
    selected: Boolean,
    accent: Color,
    onClick: () -> Unit,
) {
    Row(
        modifier = Modifier
            .clip(RoundedCornerShape(9.dp))
            .background(if (selected) accent.copy(alpha = 0.18f) else NqColors.Surface)
            .border(
                width = 1.dp,
                color = if (selected) accent else NqColors.BorderSubtle,
                shape = RoundedCornerShape(9.dp),
            )
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        Text(
            text = crate.label,
            style = NqTextStyles.PadLabel,
            color = if (selected) accent else NqColors.TextPrimary,
        )
        Box(
            modifier = Modifier
                .clip(RoundedCornerShape(5.dp))
                .background(if (selected) accent.copy(alpha = 0.25f) else NqColors.SurfaceElevated)
                .padding(horizontal = 5.dp, vertical = 1.dp),
        ) {
            Text(
                text = crate.count.toString(),
                style = NqTextStyles.MonoReadout.copy(fontSize = 10.sp),
                color = if (selected) accent else NqColors.TextSecondary,
            )
        }
    }
}

@Composable
private fun TrackCrateCard(
    track: Track,
    isHarmonicMatch: Boolean,
    loadedOnA: Boolean,
    loadedOnB: Boolean,
    inQueue: Boolean,
    onLoadA: () -> Unit,
    onLoadB: () -> Unit,
    onAddQueue: () -> Unit,
) {
    val accent = camelotAccentColor(track.camelot)
    val borderColor = when {
        loadedOnA -> NqColors.DeckAAmber.copy(alpha = 0.7f)
        loadedOnB -> NqColors.DeckBCyan.copy(alpha = 0.7f)
        isHarmonicMatch -> NqColors.NeonGreen.copy(alpha = 0.5f)
        else -> NqColors.BorderSubtle
    }

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(11.dp))
            .background(NqColors.Surface)
            .border(1.dp, borderColor, RoundedCornerShape(11.dp))
            .padding(8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        // Album/Key color accent strip
        Box(
            modifier = Modifier
                .width(4.dp)
                .height(52.dp)
                .clip(RoundedCornerShape(3.dp))
                .background(accent),
        )

        // Track metadata + Energy mini-bar
        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Text(
                text = track.title,
                style = NqTextStyles.PadLabel.copy(fontSize = 13.sp, fontWeight = FontWeight.Bold),
                color = NqColors.TextPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = "${track.artist} · ${track.genre}",
                style = NqTextStyles.MonoReadout.copy(fontSize = 11.sp),
                color = NqColors.TextSecondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                // BPM badge
                Text(
                    text = "${track.bpm.roundToInt()} BPM",
                    style = NqTextStyles.MonoReadout,
                    color = NqColors.TextPrimary,
                )

                // Camelot badge (highlighted green when harmonically compatible)
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(5.dp))
                        .background(
                            if (isHarmonicMatch) NqColors.NeonGreen.copy(alpha = 0.22f)
                            else NqColors.SurfaceElevated
                        )
                        .border(
                            1.dp,
                            if (isHarmonicMatch) NqColors.NeonGreen else NqColors.BorderStrong,
                            RoundedCornerShape(5.dp),
                        )
                        .padding(horizontal = 6.dp, vertical = 1.dp),
                ) {
                    Text(
                        text = track.camelot,
                        style = NqTextStyles.MonoKeyBadge.copy(fontSize = 10.sp),
                        color = if (isHarmonicMatch) NqColors.NeonGreen else accent,
                    )
                }

                // Energy mini-bar
                EnergyMiniBar(
                    energy = track.energy,
                    modifier = Modifier
                        .width(44.dp)
                        .height(6.dp),
                )

                // Duration
                Text(
                    text = formatDuration(track.durationSec),
                    style = NqTextStyles.MonoReadout.copy(fontSize = 10.sp),
                    color = NqColors.TextMuted,
                )
            }
        }

        // Quick-action buttons: A, B, +Q
        Row(
            horizontalArrangement = Arrangement.spacedBy(5.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            CrateActionPad(
                label = "A",
                active = loadedOnA,
                accent = NqColors.DeckAAmber,
                onClick = onLoadA,
            )
            CrateActionPad(
                label = "B",
                active = loadedOnB,
                accent = NqColors.DeckBCyan,
                onClick = onLoadB,
            )
            CrateActionPad(
                label = if (inQueue) "Q*" else "+Q",
                active = inQueue,
                accent = NqColors.Purple,
                onClick = onAddQueue,
            )
        }
    }
}

@Composable
private fun CrateActionPad(
    label: String,
    active: Boolean,
    accent: Color,
    onClick: () -> Unit,
) {
    Box(
        modifier = Modifier
            .size(width = 34.dp, height = 36.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(if (active) accent.copy(alpha = 0.26f) else NqColors.SurfaceElevated)
            .border(
                width = 1.dp,
                color = if (active) accent else NqColors.BorderStrong,
                shape = RoundedCornerShape(8.dp),
            )
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            style = NqTextStyles.PadLabel.copy(fontSize = 11.sp),
            color = if (active) accent else NqColors.TextPrimary,
        )
    }
}

@Composable
private fun EnergyMiniBar(
    energy: Float,
    modifier: Modifier = Modifier,
) {
    val clamped = energy.coerceIn(0.05f, 1f)
    val barColor = when {
        clamped >= 0.72f -> NqColors.HotPink
        clamped >= 0.45f -> NqColors.DeckAAmber
        else -> NqColors.DeckBCyan
    }
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(3.dp))
            .background(NqColors.SurfaceOverlay),
    ) {
        Box(
            modifier = Modifier
                .fillMaxHeight()
                .fillMaxWidth(clamped)
                .clip(RoundedCornerShape(3.dp))
                .background(barColor),
        )
    }
}

@Composable
private fun LibraryEmptyState(
    hasAudioPermission: Boolean,
    isSyncing: Boolean,
    onOpenServerDialog: () -> Unit,
    onRescanAudio: () -> Unit,
    onRequestAudioPermission: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(14.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(14.dp))
            .padding(20.dp),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.LibraryMusic,
                contentDescription = null,
                tint = NqColors.DeckBCyan,
                modifier = Modifier.size(36.dp),
            )
            Text(
                text = if (isSyncing) "Scanning Crate & Syncing NQ Booth..." else "No Tracks in Current Crate",
                style = NqTextStyles.PadLabel.copy(fontSize = 14.sp),
                color = NqColors.TextPrimary,
            )
            Text(
                text = "Connect to your NQ DJ FastAPI backend on LAN or scan local audio stored on your device.",
                style = NqTextStyles.MonoReadout,
                color = NqColors.TextSecondary,
            )
            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (!hasAudioPermission) {
                    Button(
                        onClick = onRequestAudioPermission,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = NqColors.DeckAAmber,
                            contentColor = NqColors.ObsidianBg,
                        ),
                    ) {
                        Icon(Icons.Rounded.FolderOpen, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("ALLOW AUDIO", style = NqTextStyles.PadLabel)
                    }
                } else {
                    OutlinedButton(onClick = onRescanAudio) {
                        Icon(Icons.Rounded.Refresh, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("RESCAN PHONE", style = NqTextStyles.PadLabel)
                    }
                }
                Button(
                    onClick = onOpenServerDialog,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = NqColors.DeckBCyan,
                        contentColor = NqColors.ObsidianBg,
                    ),
                ) {
                    Text("NQ SERVER IP", style = NqTextStyles.PadLabel)
                }
            }
        }
    }
}

@Composable
private fun ServerConnectionDialog(
    currentUrl: String,
    online: Boolean,
    aiReady: Boolean,
    groqKey: String,
    jevKey: String,
    listenerName: String,
    isSyncing: Boolean,
    onDismiss: () -> Unit,
    onSaveAndSync: (String) -> Unit,
    onSaveAiSettings: (String, String, String) -> Unit,
    onRescanPhone: () -> Unit,
) {
    var groqInput by remember(groqKey) { mutableStateOf(groqKey) }
    var jevInput by remember(jevKey) { mutableStateOf(jevKey) }
    var nameInput by remember(listenerName) { mutableStateOf(listenerName) }
    var urlInput by remember(currentUrl) { mutableStateOf(currentUrl) }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = NqColors.SurfaceElevated,
        titleContentColor = NqColors.TextPrimary,
        textContentColor = NqColors.TextSecondary,
        title = {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Box(
                    modifier = Modifier
                        .size(10.dp)
                        .clip(CircleShape)
                        .background(if (online || aiReady) NqColors.NeonGreen else NqColors.DeckAAmber),
                )
                Text(
                    text = if (aiReady) "NQ DJ STANDALONE AI & LINK" else "NQ DJ SERVER LINK",
                    style = NqTextStyles.PadLabel.copy(fontSize = 14.sp),
                    color = NqColors.TextPrimary,
                )
            }
        },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = if (aiReady) {
                        "Standalone mode is active: Groq AI voice, Audius crates, and direct YouTube streaming run on your phone without a PC."
                    } else {
                        "Add a Groq API key below to run NQ DJ standalone on your phone, or connect an optional PC server."
                    },
                    style = NqTextStyles.MonoReadout,
                    color = NqColors.TextSecondary,
                )
                OutlinedTextField(
                    value = nameInput,
                    onValueChange = { nameInput = it },
                    singleLine = true,
                    label = { Text("DJ Listener Name", style = NqTextStyles.HardwareLabel) },
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = NqColors.NeonGreen,
                        unfocusedBorderColor = NqColors.BorderStrong,
                        focusedTextColor = NqColors.TextPrimary,
                        unfocusedTextColor = NqColors.TextPrimary,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = groqInput,
                    onValueChange = { groqInput = it },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    placeholder = {
                        Text(
                            text = if (aiReady) "Bundled from build (leave blank or override)" else "gsk_...",
                            style = NqTextStyles.MonoReadout,
                            color = NqColors.TextMuted,
                        )
                    },
                    label = { Text("Groq API Key (AI & Orpheus Voice)", style = NqTextStyles.HardwareLabel) },
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = NqColors.NeonGreen,
                        unfocusedBorderColor = NqColors.BorderStrong,
                        focusedTextColor = NqColors.TextPrimary,
                        unfocusedTextColor = NqColors.TextPrimary,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = jevInput,
                    onValueChange = { jevInput = it },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    placeholder = {
                        Text(
                            text = if (aiReady) "Bundled from build (leave blank or override)" else "Optional Jev key",
                            style = NqTextStyles.MonoReadout,
                            color = NqColors.TextMuted,
                        )
                    },
                    label = { Text("Jev API Key (Optional)", style = NqTextStyles.HardwareLabel) },
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = NqColors.Purple,
                        unfocusedBorderColor = NqColors.BorderStrong,
                        focusedTextColor = NqColors.TextPrimary,
                        unfocusedTextColor = NqColors.TextPrimary,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = urlInput,
                    onValueChange = { urlInput = it },
                    singleLine = true,
                    label = { Text("Optional PC Server URL", style = NqTextStyles.HardwareLabel) },
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = NqColors.DeckBCyan,
                        unfocusedBorderColor = NqColors.BorderStrong,
                        focusedTextColor = NqColors.TextPrimary,
                        unfocusedTextColor = NqColors.TextPrimary,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedButton(
                    onClick = onRescanPhone,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Icon(Icons.Rounded.Refresh, contentDescription = null, modifier = Modifier.size(16.dp))
                    Spacer(modifier = Modifier.width(6.dp))
                    Text("RESCAN PHONE AUDIO", style = NqTextStyles.PadLabel)
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    onSaveAiSettings(groqInput, jevInput, nameInput)
                    onSaveAndSync(urlInput)
                },
                enabled = !isSyncing,
                colors = ButtonDefaults.buttonColors(
                    containerColor = NqColors.NeonGreen,
                    contentColor = NqColors.ObsidianBg,
                ),
            ) {
                Text("SAVE & SYNC", style = NqTextStyles.PadLabel)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("CANCEL", color = NqColors.TextSecondary)
            }
        },
    )
}

private fun camelotAccentColor(camelot: String): Color {
    val num = DjMath.parseCamelot(camelot)?.first ?: 8
    return when (num % 5) {
        0 -> NqColors.DeckAAmber
        1 -> NqColors.DeckBCyan
        2 -> NqColors.NeonGreen
        3 -> NqColors.Purple
        else -> NqColors.HotPink
    }
}

private fun formatDuration(seconds: Float): String {
    val total = seconds.roundToInt().coerceAtLeast(0)
    val mins = total / 60
    val secs = total % 60
    return String.format(Locale.US, "%d:%02d", mins, secs)
}

@Composable
private fun SourceModePillBar(
    isYouTubeMode: Boolean,
    onSelectTab: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier
            .height(42.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(10.dp))
            .padding(3.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        SourceModePill(
            label = "CRATES",
            icon = Icons.Rounded.LibraryMusic,
            selected = !isYouTubeMode,
            accent = NqColors.Purple,
            onClick = { onSelectTab("CRATES") },
            modifier = Modifier.weight(1f),
        )
        SourceModePill(
            label = "YT MUSIC",
            icon = Icons.Rounded.PlayCircle,
            selected = isYouTubeMode,
            accent = NqColors.HotPink,
            onClick = { onSelectTab("YOUTUBE") },
            modifier = Modifier.weight(1f),
        )
    }
}

@Composable
private fun SourceModePill(
    label: String,
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    selected: Boolean,
    accent: Color,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier
            .fillMaxHeight()
            .clip(RoundedCornerShape(8.dp))
            .background(if (selected) accent.copy(alpha = 0.22f) else Color.Transparent)
            .border(
                width = 1.dp,
                color = if (selected) accent else Color.Transparent,
                shape = RoundedCornerShape(8.dp),
            )
            .clickable(onClick = onClick)
            .padding(horizontal = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Center,
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            tint = if (selected) accent else NqColors.TextSecondary,
            modifier = Modifier.size(15.dp),
        )
        Spacer(modifier = Modifier.width(5.dp))
        Text(
            text = label,
            style = NqTextStyles.PadLabel.copy(fontSize = 11.sp),
            color = if (selected) accent else NqColors.TextSecondary,
            maxLines = 1,
        )
    }
}

@Composable
private fun YouTubeStreamSection(
    streamQuery: String,
    streamResults: List<StreamResult>,
    isSearchingStreams: Boolean,
    addingStreamId: String?,
    streamStatusMessage: String?,
    serverOnline: Boolean,
    aiReady: Boolean,
    ytMusicWebMode: Boolean,
    autoSendWebToDecks: Boolean,
    onToggleYtMusicWebMode: (Boolean) -> Unit,
    onToggleAutoSendWebToDecks: (Boolean) -> Unit,
    onSendWebTrackToDeck: (String, String, String?, DeckId?) -> Unit,
    onQueueWebTrack: (String, String, String?) -> Unit,
    onQueryChange: (String) -> Unit,
    onSearch: (String) -> Unit,
    onLoadToDeck: (StreamResult, DeckId) -> Unit,
    onQueueTrack: (StreamResult) -> Unit,
    onStartRadio: (String) -> Unit,
    onBrowseAudius: (String?) -> Unit,
    onOpenServerDialog: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (!ytMusicWebMode) {
            // Search Input + Search Button
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                StreamSearchField(
                    query = streamQuery,
                    onQueryChange = onQueryChange,
                    onSubmit = { onSearch(streamQuery) },
                    modifier = Modifier.weight(1f),
                )

                Button(
                    onClick = { onSearch(streamQuery) },
                    enabled = !isSearchingStreams && streamQuery.isNotBlank(),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = NqColors.DeckBCyan,
                        contentColor = NqColors.ObsidianBg,
                        disabledContainerColor = NqColors.SurfaceElevated,
                        disabledContentColor = NqColors.TextMuted,
                    ),
                    shape = RoundedCornerShape(10.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 0.dp),
                    modifier = Modifier.height(42.dp),
                ) {
                    Text("SEARCH", style = NqTextStyles.PadLabel.copy(fontSize = 11.sp))
                }
            }
        }

        // AUTO RADIO Button + BRAVE YT MUSIC WEB toggle + Stream info badge
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Button(
                onClick = { onStartRadio(streamQuery) },
                enabled = !isSearchingStreams,
                colors = ButtonDefaults.buttonColors(
                    containerColor = NqColors.NeonGreen,
                    contentColor = NqColors.ObsidianBg,
                ),
                shape = RoundedCornerShape(10.dp),
                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 7.dp),
                modifier = Modifier.height(36.dp),
            ) {
                Icon(
                    imageVector = Icons.Rounded.Radio,
                    contentDescription = null,
                    modifier = Modifier.size(15.dp),
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text("AUTO RADIO", style = NqTextStyles.PadLabel.copy(fontSize = 10.sp))
            }

            val webBtnBg = if (ytMusicWebMode) NqColors.HotPink else NqColors.SurfaceElevated
            val webBtnFg = if (ytMusicWebMode) NqColors.ObsidianBg else NqColors.HotPink
            Box(
                modifier = Modifier
                    .height(36.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(webBtnBg)
                    .border(1.dp, NqColors.HotPink.copy(alpha = 0.7f), RoundedCornerShape(10.dp))
                    .clickable { onToggleYtMusicWebMode(!ytMusicWebMode) }
                    .padding(horizontal = 10.dp),
                contentAlignment = Alignment.Center,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Language,
                        contentDescription = null,
                        tint = webBtnFg,
                        modifier = Modifier.size(14.dp),
                    )
                    Text(
                        text = if (ytMusicWebMode) "LIST VIEW" else "YT MUSIC WEB",
                        style = NqTextStyles.PadLabel.copy(fontSize = 10.sp),
                        color = webBtnFg,
                    )
                }
            }

            Box(
                modifier = Modifier
                    .weight(1f)
                    .height(36.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(NqColors.Surface)
                    .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(10.dp))
                    .padding(horizontal = 8.dp),
                contentAlignment = Alignment.CenterStart,
            ) {
                Text(
                    text = if (ytMusicWebMode) {
                        "AD-FREE BRAVE MODE"
                    } else if (streamResults.isNotEmpty()) {
                        "${streamResults.size} TRACKS READY"
                    } else {
                        "YT MUSIC & AUDIUS"
                    },
                    style = NqTextStyles.HardwareLabel.copy(fontSize = 9.sp),
                    color = NqColors.TextSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }

        // Live status banner when searching / downloading & analysing
        if (isSearchingStreams || addingStreamId != null || !streamStatusMessage.isNullOrBlank()) {
            val isBusy = isSearchingStreams || addingStreamId != null
            val bannerAccent = if (isBusy) NqColors.DeckAAmber else NqColors.DeckBCyan
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(9.dp))
                    .background(bannerAccent.copy(alpha = 0.14f))
                    .border(1.dp, bannerAccent.copy(alpha = 0.55f), RoundedCornerShape(9.dp))
                    .padding(horizontal = 10.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (isBusy) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(15.dp),
                        strokeWidth = 2.dp,
                        color = bannerAccent,
                    )
                }
                Text(
                    text = streamStatusMessage ?: "Extracting & caching...",
                    style = NqTextStyles.MonoReadout,
                    color = NqColors.TextPrimary,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }

        if (ytMusicWebMode) {
            YouTubeMusicWebPlayer(
                autoSendToDecks = autoSendWebToDecks,
                onToggleAutoSend = onToggleAutoSendWebToDecks,
                onSendToDeck = onSendWebTrackToDeck,
                onQueueTrack = onQueueWebTrack,
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
            )
        } else if (streamResults.isEmpty()) {
            YouTubeEmptyState(
                serverOnline = serverOnline,
                aiReady = aiReady,
                isSearching = isSearchingStreams,
                onQuickSearch = { tag ->
                    onQueryChange(tag)
                    onSearch(tag)
                },
                onBrowseAudius = { onBrowseAudius(null) },
                onOpenServerDialog = onOpenServerDialog,
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
            )
        } else {
            LazyColumn(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
                verticalArrangement = Arrangement.spacedBy(7.dp),
                contentPadding = PaddingValues(bottom = 8.dp),
            ) {
                items(streamResults, key = { "${it.platform}_${it.id}" }) { item ->
                    StreamResultCard(
                        item = item,
                        isAdding = addingStreamId == item.id,
                        anyAdding = addingStreamId != null,
                        onLoadA = { onLoadToDeck(item, DeckId.A) },
                        onLoadB = { onLoadToDeck(item, DeckId.B) },
                        onQueue = { onQueueTrack(item) },
                    )
                }
            }
        }
    }
}

@Composable
private fun StreamSearchField(
    query: String,
    onQueryChange: (String) -> Unit,
    onSubmit: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier
            .height(42.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(10.dp))
            .padding(horizontal = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            imageVector = Icons.Rounded.Search,
            contentDescription = "Search YouTube or TikTok",
            tint = NqColors.HotPink,
            modifier = Modifier.size(18.dp),
        )
        Spacer(modifier = Modifier.width(8.dp))
        Box(modifier = Modifier.weight(1f)) {
            if (query.isEmpty()) {
                Text(
                    text = "Search YouTube Music / Audius or paste URL...",
                    style = NqTextStyles.MonoReadout,
                    color = NqColors.TextMuted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            BasicTextField(
                value = query,
                onValueChange = onQueryChange,
                singleLine = true,
                textStyle = NqTextStyles.MonoTime.copy(color = NqColors.TextPrimary),
                cursorBrush = SolidColor(NqColors.HotPink),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { onSubmit() }),
                modifier = Modifier.fillMaxWidth(),
            )
        }
        if (query.isNotEmpty()) {
            IconButton(
                onClick = { onQueryChange("") },
                modifier = Modifier.size(26.dp),
            ) {
                Icon(
                    imageVector = Icons.Rounded.Close,
                    contentDescription = "Clear search",
                    tint = NqColors.TextSecondary,
                    modifier = Modifier.size(16.dp),
                )
            }
        }
    }
}

@Composable
private fun StreamResultCard(
    item: StreamResult,
    isAdding: Boolean,
    anyAdding: Boolean,
    onLoadA: () -> Unit,
    onLoadB: () -> Unit,
    onQueue: () -> Unit,
) {
    val isTikTok = item.platform.contains("tiktok", ignoreCase = true)
    val isAudius = item.platform.contains("audius", ignoreCase = true)
    val isYtMusic = item.platform.contains("music", ignoreCase = true)
    val platformAccent = when {
        isAudius -> NqColors.NeonGreen
        isTikTok -> NqColors.DeckBCyan
        else -> NqColors.HotPink
    }
    val platformTag = when {
        isAudius -> "AUD"
        isYtMusic -> "YTM"
        isTikTok -> "TT"
        else -> "YT"
    }

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(11.dp))
            .background(NqColors.Surface)
            .border(
                width = 1.dp,
                color = if (isAdding) NqColors.DeckAAmber else NqColors.BorderSubtle,
                shape = RoundedCornerShape(11.dp),
            )
            .padding(8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(
            modifier = Modifier
                .width(4.dp)
                .height(50.dp)
                .clip(RoundedCornerShape(3.dp))
                .background(platformAccent),
        )

        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Text(
                text = item.title,
                style = NqTextStyles.PadLabel.copy(fontSize = 13.sp, fontWeight = FontWeight.Bold),
                color = NqColors.TextPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(4.dp))
                        .background(platformAccent.copy(alpha = 0.2f))
                        .padding(horizontal = 5.dp, vertical = 1.dp),
                ) {
                    Text(
                        text = platformTag,
                        style = NqTextStyles.HardwareLabel.copy(fontSize = 9.sp),
                        color = platformAccent,
                    )
                }
                Text(
                    text = item.artist.ifBlank { "YouTube" },
                    style = NqTextStyles.MonoReadout.copy(fontSize = 11.sp),
                    color = NqColors.TextSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
                if (item.durationSec > 0f) {
                    Text(
                        text = "· ${formatDuration(item.durationSec)}",
                        style = NqTextStyles.MonoReadout.copy(fontSize = 10.sp),
                        color = NqColors.TextMuted,
                    )
                }
            }
        }

        if (isAdding) {
            CircularProgressIndicator(
                modifier = Modifier
                    .padding(horizontal = 10.dp)
                    .size(22.dp),
                strokeWidth = 2.2.dp,
                color = NqColors.DeckAAmber,
            )
        } else {
            Row(
                horizontalArrangement = Arrangement.spacedBy(4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                StreamLoadButton(
                    label = "LOAD A",
                    accent = NqColors.DeckAAmber,
                    enabled = !anyAdding,
                    onClick = onLoadA,
                )
                StreamLoadButton(
                    label = "LOAD B",
                    accent = NqColors.DeckBCyan,
                    enabled = !anyAdding,
                    onClick = onLoadB,
                )
                CrateActionPad(
                    label = "+Q",
                    active = false,
                    accent = NqColors.Purple,
                    onClick = { if (!anyAdding) onQueue() },
                )
            }
        }
    }
}

@Composable
private fun StreamLoadButton(
    label: String,
    accent: Color,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Box(
        modifier = Modifier
            .height(36.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(if (enabled) accent.copy(alpha = 0.22f) else NqColors.SurfaceElevated)
            .border(
                width = 1.dp,
                color = if (enabled) accent else NqColors.BorderSubtle,
                shape = RoundedCornerShape(8.dp),
            )
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 8.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            style = NqTextStyles.PadLabel.copy(fontSize = 10.sp),
            color = if (enabled) accent else NqColors.TextMuted,
            maxLines = 1,
        )
    }
}

@Composable
private fun YouTubeEmptyState(
    serverOnline: Boolean,
    aiReady: Boolean,
    isSearching: Boolean,
    onQuickSearch: (String) -> Unit,
    onBrowseAudius: () -> Unit,
    onOpenServerDialog: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val quickTags = listOf("Amapiano", "Deep House", "Afrobeats", "Tech House")
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(14.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(14.dp))
            .padding(18.dp),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.PlayCircle,
                contentDescription = null,
                tint = NqColors.HotPink,
                modifier = Modifier.size(36.dp),
            )
            Text(
                text = if (isSearching) "Searching Streams..." else "Spin YouTube & Audius Direct",
                style = NqTextStyles.PadLabel.copy(fontSize = 14.sp),
                color = NqColors.TextPrimary,
            )
            Text(
                text = "Runs standalone on your phone: search artist/title, browse trending Audius, or tap AUTO RADIO for nonstop AI mixes.",
                style = NqTextStyles.MonoReadout,
                color = NqColors.TextSecondary,
            )
            LazyRow(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                items(quickTags, key = { it }) { tag ->
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(8.dp))
                            .background(NqColors.SurfaceElevated)
                            .border(1.dp, NqColors.BorderStrong, RoundedCornerShape(8.dp))
                            .clickable { onQuickSearch(tag) }
                            .padding(horizontal = 10.dp, vertical = 6.dp),
                    ) {
                        Text(
                            text = tag,
                            style = NqTextStyles.PadLabel.copy(fontSize = 11.sp),
                            color = NqColors.DeckBCyan,
                        )
                    }
                }
            }
            Button(
                onClick = onBrowseAudius,
                enabled = !isSearching,
                colors = ButtonDefaults.buttonColors(
                    containerColor = NqColors.NeonGreen,
                    contentColor = NqColors.ObsidianBg,
                ),
            ) {
                Icon(Icons.AutoMirrored.Rounded.TrendingUp, contentDescription = null, modifier = Modifier.size(16.dp))
                Spacer(modifier = Modifier.width(6.dp))
                Text("TRENDING AUDIUS", style = NqTextStyles.PadLabel)
            }
            if (!serverOnline && !aiReady) {
                Button(
                    onClick = onOpenServerDialog,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = NqColors.DeckAAmber,
                        contentColor = NqColors.ObsidianBg,
                    ),
                ) {
                    Text("SET AI KEYS OR SERVER", style = NqTextStyles.PadLabel)
                }
            }
        }
    }
}
