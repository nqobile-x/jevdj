package com.nqdj.app.ui.decks

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.LockOpen
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Sync
import androidx.compose.material3.Icon
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.nqdj.app.model.AvatarState
import com.nqdj.app.model.DeckId
import com.nqdj.app.model.DeckState
import com.nqdj.app.model.DjMath
import com.nqdj.app.model.StemMode
import com.nqdj.app.model.VuLevels
import com.nqdj.app.ui.components.NqAvatarMiniBooth
import com.nqdj.app.ui.components.VuMeterBar
import com.nqdj.app.ui.components.WaveformView
import com.nqdj.app.ui.theme.NqColors
import com.nqdj.app.ui.theme.NqTextStyles
import com.nqdj.app.ui.theme.deckAccentColor
import java.util.Locale
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin

private val ROLL_PAD_OPTIONS = listOf(
    "1/2" to 0.5f,
    "1/4" to 0.25f,
    "1/8" to 0.125f,
    "1/16" to 0.0625f,
)

private val LOOP_BAR_OPTIONS = listOf(1, 4, 8)

/**
 * Responsive dual-deck performance screen:
 * - Portrait (< 680.dp): Deck A / Deck B selector pill + live mini-monitor strip for the inactive deck.
 * - Landscape / Tablet (>= 680.dp): side-by-side Deck A and Deck B consoles.
 */
@Composable
fun DeckScreen(
    deckA: DeckState,
    deckB: DeckState,
    vuLevels: VuLevels,
    onTogglePlay: (DeckId) -> Unit,
    onCue: (DeckId) -> Unit,
    onSync: (DeckId) -> Unit,
    onSeek: (DeckId, Float) -> Unit,
    onNudge: (DeckId, Float) -> Unit,
    onRateChange: (DeckId, Float) -> Unit,
    onToggleAutoPitch: (DeckId, Boolean) -> Unit,
    onToggleLoop: (DeckId, Int) -> Unit,
    onToggleSlip: (DeckId) -> Unit,
    onRollHold: (DeckId, Float, Boolean) -> Unit,
    onTriggerHotCue: (DeckId, Int) -> Unit,
    onClearHotCue: (DeckId, Int) -> Unit,
    onStemSelect: (DeckId, StemMode) -> Unit,
    modifier: Modifier = Modifier,
    selectedDeckId: DeckId? = null,
    onSelectDeck: ((DeckId) -> Unit)? = null,
    avatarState: AvatarState = AvatarState(),
    masterBpm: Float = 120f,
    crossfader: Float = 0.5f,
    autoDjEnabled: Boolean = false,
    onToggleAutoDj: () -> Unit = {},
    onOpenAutoDj: () -> Unit = {},
) {
    var internalSelectedDeck by rememberSaveable { mutableStateOf(DeckId.A) }
    val activeDeckId = selectedDeckId ?: internalSelectedDeck
    val updateSelectedDeck: (DeckId) -> Unit = { id ->
        internalSelectedDeck = id
        onSelectDeck?.invoke(id)
    }

    BoxWithConstraints(
        modifier = modifier
            .fillMaxSize()
            .background(NqColors.ObsidianBg),
    ) {
        val isWide = maxWidth >= 680.dp
        if (isWide) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 8.dp, vertical = 6.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                NqAvatarMiniBooth(
                    avatar = avatarState,
                    masterBpm = masterBpm,
                    crossfader = crossfader,
                    vuLevels = vuLevels,
                    autoDjEnabled = autoDjEnabled,
                    onToggleAutoDj = onToggleAutoDj,
                    onAvatarTap = onOpenAutoDj,
                )

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    DeckConsolePanel(
                        state = deckA,
                        otherState = deckB,
                        deckVu = vuLevels.deckA,
                        onTogglePlay = onTogglePlay,
                        onCue = onCue,
                        onSync = onSync,
                        onSeek = onSeek,
                        onNudge = onNudge,
                        onRateChange = onRateChange,
                        onToggleAutoPitch = onToggleAutoPitch,
                        onToggleLoop = onToggleLoop,
                        onToggleSlip = onToggleSlip,
                        onRollHold = onRollHold,
                        onTriggerHotCue = onTriggerHotCue,
                        onClearHotCue = onClearHotCue,
                        onStemSelect = onStemSelect,
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxHeight()
                            .verticalScroll(rememberScrollState()),
                    )
                    DeckConsolePanel(
                        state = deckB,
                        otherState = deckA,
                        deckVu = vuLevels.deckB,
                        onTogglePlay = onTogglePlay,
                        onCue = onCue,
                        onSync = onSync,
                        onSeek = onSeek,
                        onNudge = onNudge,
                        onRateChange = onRateChange,
                        onToggleAutoPitch = onToggleAutoPitch,
                        onToggleLoop = onToggleLoop,
                        onToggleSlip = onToggleSlip,
                        onRollHold = onRollHold,
                        onTriggerHotCue = onTriggerHotCue,
                        onClearHotCue = onClearHotCue,
                        onStemSelect = onStemSelect,
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxHeight()
                            .verticalScroll(rememberScrollState()),
                    )
                }
            }
        } else {
            val focusDeck = if (activeDeckId == DeckId.A) deckA else deckB
            val otherDeck = if (activeDeckId == DeckId.A) deckB else deckA
            val focusVu = if (activeDeckId == DeckId.A) vuLevels.deckA else vuLevels.deckB
            val otherVu = if (activeDeckId == DeckId.A) vuLevels.deckB else vuLevels.deckA

            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 10.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                NqAvatarMiniBooth(
                    avatar = avatarState,
                    masterBpm = masterBpm,
                    crossfader = crossfader,
                    vuLevels = vuLevels,
                    autoDjEnabled = autoDjEnabled,
                    onToggleAutoDj = onToggleAutoDj,
                    onAvatarTap = onOpenAutoDj,
                )

                PortraitDeckSwitcherRow(
                    activeDeckId = activeDeckId,
                    otherDeck = otherDeck,
                    otherVu = otherVu,
                    onSelectDeck = updateSelectedDeck,
                    onToggleOtherPlay = { onTogglePlay(otherDeck.id) },
                )

                DeckConsolePanel(
                    state = focusDeck,
                    otherState = otherDeck,
                    deckVu = focusVu,
                    onTogglePlay = onTogglePlay,
                    onCue = onCue,
                    onSync = onSync,
                    onSeek = onSeek,
                    onNudge = onNudge,
                    onRateChange = onRateChange,
                    onToggleAutoPitch = onToggleAutoPitch,
                    onToggleLoop = onToggleLoop,
                    onToggleSlip = onToggleSlip,
                    onRollHold = onRollHold,
                    onTriggerHotCue = onTriggerHotCue,
                    onClearHotCue = onClearHotCue,
                    onStemSelect = onStemSelect,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
    }
}

@Composable
private fun PortraitDeckSwitcherRow(
    activeDeckId: DeckId,
    otherDeck: DeckState,
    otherVu: Float,
    onSelectDeck: (DeckId) -> Unit,
    onToggleOtherPlay: () -> Unit,
) {
    val otherColor = deckAccentColor(otherDeck.id)

    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        // Deck A / B selector pill
        Row(
            modifier = Modifier
                .clip(RoundedCornerShape(10.dp))
                .background(NqColors.Surface)
                .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(10.dp))
                .padding(3.dp),
            horizontalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            DeckId.entries.forEach { id ->
                val selected = id == activeDeckId
                val color = deckAccentColor(id)
                Box(
                    modifier = Modifier
                        .heightIn(min = 38.dp)
                        .clip(RoundedCornerShape(7.dp))
                        .background(if (selected) color else Color.Transparent)
                        .clickable { onSelectDeck(id) }
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = id.name,
                        style = NqTextStyles.PadLabel,
                        color = if (selected) NqColors.ObsidianBg else color,
                        fontSize = 12.sp,
                    )
                }
            }
        }

        // Mini-monitor strip for the inactive deck
        Row(
            modifier = Modifier
                .weight(1f)
                .heightIn(min = 44.dp)
                .clip(RoundedCornerShape(10.dp))
                .background(NqColors.Surface)
                .border(
                    width = 1.dp,
                    color = if (otherDeck.playing) otherColor.copy(alpha = 0.55f) else NqColors.BorderSubtle,
                    shape = RoundedCornerShape(10.dp),
                )
                .clickable { onSelectDeck(otherDeck.id) }
                .padding(horizontal = 10.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(22.dp)
                    .clip(RoundedCornerShape(6.dp))
                    .background(otherColor.copy(alpha = 0.16f))
                    .border(1.dp, otherColor.copy(alpha = 0.5f), RoundedCornerShape(6.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = otherDeck.id.name,
                    style = NqTextStyles.PadLabel,
                    color = otherColor,
                    fontSize = 10.sp,
                )
            }

            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = otherDeck.track?.title ?: "Deck ${otherDeck.id.name} Empty",
                    color = if (otherDeck.track != null) NqColors.TextPrimary else NqColors.TextMuted,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Row(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    val bpm = (otherDeck.track?.bpm ?: 0f) * otherDeck.rate
                    Text(
                        text = if (bpm > 0f) String.format(Locale.US, "%.1f BPM", bpm) else "--.- BPM",
                        style = NqTextStyles.MonoReadout,
                        color = otherColor,
                        fontSize = 10.sp,
                    )
                    VuMeterBar(
                        level = otherVu,
                        vertical = false,
                        segmentCount = 8,
                        modifier = Modifier
                            .weight(1f)
                            .height(6.dp),
                    )
                }
            }

            Box(
                modifier = Modifier
                    .size(32.dp)
                    .clip(CircleShape)
                    .background(if (otherDeck.playing) otherColor.copy(alpha = 0.22f) else NqColors.SurfaceElevated)
                    .border(1.dp, if (otherDeck.playing) otherColor else NqColors.BorderStrong, CircleShape)
                    .clickable(enabled = otherDeck.track != null) { onToggleOtherPlay() },
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = if (otherDeck.playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                    contentDescription = "Deck ${otherDeck.id.name} Play",
                    tint = if (otherDeck.playing) otherColor else NqColors.TextSecondary,
                    modifier = Modifier.size(18.dp),
                )
            }
        }
    }
}

@Composable
private fun DeckConsolePanel(
    state: DeckState,
    otherState: DeckState,
    deckVu: Float,
    onTogglePlay: (DeckId) -> Unit,
    onCue: (DeckId) -> Unit,
    onSync: (DeckId) -> Unit,
    onSeek: (DeckId, Float) -> Unit,
    onNudge: (DeckId, Float) -> Unit,
    onRateChange: (DeckId, Float) -> Unit,
    onToggleAutoPitch: (DeckId, Boolean) -> Unit,
    onToggleLoop: (DeckId, Int) -> Unit,
    onToggleSlip: (DeckId) -> Unit,
    onRollHold: (DeckId, Float, Boolean) -> Unit,
    onTriggerHotCue: (DeckId, Int) -> Unit,
    onClearHotCue: (DeckId, Int) -> Unit,
    onStemSelect: (DeckId, StemMode) -> Unit,
    modifier: Modifier = Modifier,
) {
    val accent = deckAccentColor(state.id)
    val track = state.track
    val harmonicCompatible = track != null && otherState.track != null &&
        DjMath.isCamelotCompatible(track.camelot, otherState.track?.camelot)

    Column(
        modifier = modifier
            .clip(RoundedCornerShape(12.dp))
            .background(NqColors.Surface)
            .border(
                width = 1.dp,
                color = if (state.playing) accent.copy(alpha = 0.45f) else NqColors.BorderSubtle,
                shape = RoundedCornerShape(12.dp),
            )
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        // 1. Header: Deck badge, track title & artist, Key pill, BPM, Time, Pitch %, Auto-Gain badge
        DeckHeaderCard(
            state = state,
            accent = accent,
            deckVu = deckVu,
            harmonicCompatible = harmonicCompatible,
        )

        // 2. Interactive Dual-Layer Waveform
        WaveformView(
            peaks = state.peaks.ifEmpty { track?.peaks.orEmpty() },
            positionSec = state.positionSec,
            durationSec = state.durationSec,
            bpm = (track?.bpm ?: 120f) * state.rate,
            hotCues = state.hotCues,
            loopBars = state.loopBars,
            deckColor = accent,
            loading = state.loading,
            onSeek = { pos -> onSeek(state.id, pos) },
        )

        // 3. Jog Platter + Transport Controls + Pitch Fader
        DeckTransportAndPitchCard(
            state = state,
            accent = accent,
            onTogglePlay = { onTogglePlay(state.id) },
            onCue = { onCue(state.id) },
            onSync = { onSync(state.id) },
            onNudge = { delta -> onNudge(state.id, delta) },
            onRateChange = { rate -> onRateChange(state.id, rate) },
            onToggleAutoPitch = { enabled -> onToggleAutoPitch(state.id, enabled) },
        )

        // 4. Performance Pads Card (LOOP + SLIP, ROLL stutter hold, HOT CUES, 4-STEM Isolator)
        DeckPerformancePadsCard(
            state = state,
            accent = accent,
            onToggleLoop = { bars -> onToggleLoop(state.id, bars) },
            onToggleSlip = { onToggleSlip(state.id) },
            onRollHold = { beats, pressed -> onRollHold(state.id, beats, pressed) },
            onTriggerHotCue = { idx -> onTriggerHotCue(state.id, idx) },
            onClearHotCue = { idx -> onClearHotCue(state.id, idx) },
            onStemSelect = { mode -> onStemSelect(state.id, mode) },
        )
    }
}

@Composable
private fun DeckHeaderCard(
    state: DeckState,
    accent: Color,
    deckVu: Float,
    harmonicCompatible: Boolean,
) {
    val track = state.track
    val effectiveBpm = (track?.bpm ?: 0f) * state.rate
    val pitchPct = (state.rate - 1f) * 100f
    val autoGainDb = DjMath.computeAutoGainDb(track?.loudnessDb)
    val remainingSec = max(0f, state.durationSec - state.positionSec)

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .background(NqColors.SurfaceElevated)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(8.dp))
            .padding(8.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            // Deck A/B Badge
            Box(
                modifier = Modifier
                    .size(32.dp)
                    .clip(RoundedCornerShape(7.dp))
                    .background(accent.copy(alpha = if (state.playing) 0.25f else 0.14f))
                    .border(1.5.dp, accent, RoundedCornerShape(7.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = state.id.name,
                    style = NqTextStyles.PadLabel,
                    color = accent,
                    fontSize = 14.sp,
                )
            }

            // Track title & artist
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = track?.title ?: "LOAD A TRACK FROM CRATES",
                    color = if (track != null) NqColors.TextPrimary else NqColors.TextMuted,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = track?.let { "${it.artist}  -  ${it.genre.ifBlank { "Unknown" }}" }
                        ?: "Tap A or B in Crates tab",
                    color = NqColors.TextSecondary,
                    fontSize = 11.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }

            // Camelot Key Pill
            val keyText = track?.camelot?.ifBlank { "--" } ?: "--"
            val keyColor = if (harmonicCompatible) NqColors.NeonGreen else accent
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(6.dp))
                    .background(keyColor.copy(alpha = 0.15f))
                    .border(1.dp, keyColor.copy(alpha = 0.7f), RoundedCornerShape(6.dp))
                    .padding(horizontal = 8.dp, vertical = 4.dp),
            ) {
                Text(
                    text = keyText,
                    style = NqTextStyles.MonoKeyBadge,
                    color = keyColor,
                )
            }
        }

        // Metrics row: BPM, Elapsed / Remaining, Pitch %, Auto-Gain badge, Mini VU
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                verticalAlignment = Alignment.Bottom,
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Text(
                    text = if (effectiveBpm > 0f) String.format(Locale.US, "%.1f", effectiveBpm) else "---.-",
                    style = NqTextStyles.MonoBpm,
                    color = accent,
                )
                Text(
                    text = "BPM",
                    style = NqTextStyles.HardwareLabel,
                    color = NqColors.TextMuted,
                    modifier = Modifier.padding(bottom = 3.dp),
                )
            }

            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(
                    text = "${formatTime(state.positionSec)} / -${formatTime(remainingSec)}",
                    style = NqTextStyles.MonoTime,
                    color = NqColors.TextPrimary,
                )
                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    val pitchSign = if (pitchPct >= 0.05f) "+" else ""
                    Text(
                        text = String.format(Locale.US, "%s%.1f%%", pitchSign, pitchPct),
                        style = NqTextStyles.MonoReadout,
                        color = if (abs(pitchPct) > 0.1f) accent else NqColors.TextSecondary,
                    )

                    val gainSign = if (autoGainDb >= 0.05f) "+" else ""
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(4.dp))
                            .background(NqColors.ObsidianBg)
                            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(4.dp))
                            .padding(horizontal = 5.dp, vertical = 1.dp),
                    ) {
                        Text(
                            text = String.format(Locale.US, "AG %s%.1fdB", gainSign, autoGainDb),
                            style = NqTextStyles.MonoReadout,
                            color = NqColors.NeonGreen,
                            fontSize = 9.sp,
                        )
                    }
                }
            }

            VuMeterBar(
                level = deckVu,
                vertical = false,
                segmentCount = 10,
                modifier = Modifier
                    .width(56.dp)
                    .height(10.dp),
            )
        }
    }
}

@Composable
private fun DeckTransportAndPitchCard(
    state: DeckState,
    accent: Color,
    onTogglePlay: () -> Unit,
    onCue: () -> Unit,
    onSync: () -> Unit,
    onNudge: (Float) -> Unit,
    onRateChange: (Float) -> Unit,
    onToggleAutoPitch: (Boolean) -> Unit,
) {
    val hasTrack = state.track != null
    val latestOnNudge by rememberUpdatedState(onNudge)
    val latestOnRateChange by rememberUpdatedState(onRateChange)

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .background(NqColors.SurfaceElevated)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(8.dp))
            .padding(8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // Tactile Spinning Jog Wheel (touch horizontal drag to scrub/nudge)
            Box(
                modifier = Modifier
                    .size(72.dp)
                    .pointerInput(hasTrack) {
                        if (!hasTrack) return@pointerInput
                        detectHorizontalDragGestures { change, dragAmount ->
                            change.consume()
                            latestOnNudge(dragAmount * 0.012f)
                        }
                    },
                contentAlignment = Alignment.Center,
            ) {
                Canvas(modifier = Modifier.fillMaxSize()) {
                    val radius = size.minDimension / 2f
                    val center = Offset(size.width / 2f, size.height / 2f)

                    drawCircle(
                        brush = Brush.radialGradient(
                            colors = listOf(Color(0xFF1F2836), Color(0xFF0A0D12)),
                            center = center,
                            radius = radius,
                        ),
                        radius = radius,
                        center = center,
                    )
                    drawCircle(
                        color = if (state.playing) accent else NqColors.BorderStrong,
                        radius = radius - 2f,
                        center = center,
                        style = Stroke(width = if (state.playing) 2.5.dp.toPx() else 1.5.dp.toPx()),
                    )
                    drawCircle(
                        color = NqColors.BorderSubtle,
                        radius = radius * 0.68f,
                        center = center,
                        style = Stroke(width = 1.dp.toPx()),
                    )
                    drawCircle(
                        color = NqColors.BorderSubtle,
                        radius = radius * 0.44f,
                        center = center,
                        style = Stroke(width = 1.dp.toPx()),
                    )

                    // Spinning vinyl needle / marker (33.3 RPM = ~200 deg/sec)
                    val angleRad = ((state.positionSec * 200f) - 90f) * (PI / 180.0)
                    val innerR = radius * 0.25f
                    val outerR = radius * 0.85f
                    drawLine(
                        color = if (state.playing) accent else NqColors.TextSecondary,
                        start = Offset(
                            center.x + (cos(angleRad) * innerR).toFloat(),
                            center.y + (sin(angleRad) * innerR).toFloat(),
                        ),
                        end = Offset(
                            center.x + (cos(angleRad) * outerR).toFloat(),
                            center.y + (sin(angleRad) * outerR).toFloat(),
                        ),
                        strokeWidth = 3.dp.toPx(),
                        cap = StrokeCap.Round,
                    )
                    drawCircle(
                        color = accent.copy(alpha = 0.2f),
                        radius = radius * 0.22f,
                        center = center,
                    )
                }
                Text(
                    text = state.id.name,
                    style = NqTextStyles.HardwareLabel,
                    color = accent,
                    fontSize = 10.sp,
                )
            }

            // Transport Buttons: PLAY/PAUSE, CUE, SYNC
            Row(
                modifier = Modifier.weight(1f),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                val playBg by animateColorAsState(
                    targetValue = if (state.playing) NqColors.NeonGreen.copy(alpha = 0.2f) else NqColors.SurfaceOverlay,
                    label = "playBg",
                )
                val playBorder = if (state.playing) NqColors.NeonGreen else accent

                // PLAY / PAUSE
                Box(
                    modifier = Modifier
                        .weight(1.2f)
                        .height(48.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(playBg)
                        .border(1.5.dp, if (hasTrack) playBorder else NqColors.BorderSubtle, RoundedCornerShape(8.dp))
                        .clickable(enabled = hasTrack) { onTogglePlay() },
                    contentAlignment = Alignment.Center,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Icon(
                            imageVector = if (state.playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                            contentDescription = "Play or Pause",
                            tint = if (state.playing) NqColors.NeonGreen else if (hasTrack) accent else NqColors.TextMuted,
                            modifier = Modifier.size(20.dp),
                        )
                        Text(
                            text = if (state.playing) "PAUSE" else "PLAY",
                            style = NqTextStyles.PadLabel,
                            color = if (state.playing) NqColors.NeonGreen else if (hasTrack) NqColors.TextPrimary else NqColors.TextMuted,
                        )
                    }
                }

                // CUE
                Box(
                    modifier = Modifier
                        .weight(0.9f)
                        .height(48.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(NqColors.SurfaceOverlay)
                        .border(1.dp, if (hasTrack) accent.copy(alpha = 0.7f) else NqColors.BorderSubtle, RoundedCornerShape(8.dp))
                        .clickable(enabled = hasTrack) { onCue() },
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = "CUE",
                        style = NqTextStyles.PadLabel,
                        color = if (hasTrack) accent else NqColors.TextMuted,
                    )
                }

                // SYNC
                Box(
                    modifier = Modifier
                        .weight(0.9f)
                        .height(48.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(NqColors.SurfaceOverlay)
                        .border(1.dp, if (hasTrack) NqColors.BorderStrong else NqColors.BorderSubtle, RoundedCornerShape(8.dp))
                        .clickable(enabled = hasTrack) { onSync() },
                    contentAlignment = Alignment.Center,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Sync,
                            contentDescription = "Sync BPM",
                            tint = if (hasTrack) NqColors.TextPrimary else NqColors.TextMuted,
                            modifier = Modifier.size(15.dp),
                        )
                        Text(
                            text = "SYNC",
                            style = NqTextStyles.PadLabel,
                            color = if (hasTrack) NqColors.TextPrimary else NqColors.TextMuted,
                        )
                    }
                }
            }
        }

        // Pitch Fader + AUTO PITCH lock toggle
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(
                text = "PITCH",
                style = NqTextStyles.HardwareLabel,
                color = NqColors.TextSecondary,
            )

            Box(
                modifier = Modifier
                    .weight(1f)
                    .pointerInput(Unit) {
                        detectTapGestures(onDoubleTap = { latestOnRateChange(1f) })
                    },
            ) {
                Slider(
                    value = state.rate,
                    onValueChange = onRateChange,
                    valueRange = DjMath.MIN_RATE..DjMath.MAX_RATE,
                    colors = SliderDefaults.colors(
                        thumbColor = accent,
                        activeTrackColor = accent,
                        inactiveTrackColor = NqColors.BorderStrong,
                    ),
                    modifier = Modifier.height(32.dp),
                )
            }

            val autoPitchColor = if (state.autoPitch) NqColors.NeonGreen else NqColors.TextMuted
            Row(
                modifier = Modifier
                    .heightIn(min = 34.dp)
                    .clip(RoundedCornerShape(6.dp))
                    .background(if (state.autoPitch) NqColors.NeonGreen.copy(alpha = 0.14f) else NqColors.ObsidianBg)
                    .border(1.dp, if (state.autoPitch) NqColors.NeonGreen else NqColors.BorderStrong, RoundedCornerShape(6.dp))
                    .clickable { onToggleAutoPitch(!state.autoPitch) }
                    .padding(horizontal = 8.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Icon(
                    imageVector = if (state.autoPitch) Icons.Rounded.Lock else Icons.Rounded.LockOpen,
                    contentDescription = "Auto Pitch Lock",
                    tint = autoPitchColor,
                    modifier = Modifier.size(13.dp),
                )
                Text(
                    text = "AUTO PITCH",
                    style = NqTextStyles.HardwareLabel,
                    color = autoPitchColor,
                    fontSize = 9.sp,
                )
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun DeckPerformancePadsCard(
    state: DeckState,
    accent: Color,
    onToggleLoop: (Int) -> Unit,
    onToggleSlip: () -> Unit,
    onRollHold: (Float, Boolean) -> Unit,
    onTriggerHotCue: (Int) -> Unit,
    onClearHotCue: (Int) -> Unit,
    onStemSelect: (StemMode) -> Unit,
) {
    val hasTrack = state.track != null

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .background(NqColors.SurfaceElevated)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(8.dp))
            .padding(8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        // Row 1: LOOP (1, 4, 8 bars) + SLIP toggle
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(
                text = "LOOP & SLIP",
                style = NqTextStyles.HardwareLabel,
                color = NqColors.TextSecondary,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                LOOP_BAR_OPTIONS.forEach { bars ->
                    val active = state.loopBars == bars
                    HardwarePad(
                        label = "${bars}B LOOP",
                        active = active,
                        activeColor = NqColors.NeonGreen,
                        enabled = hasTrack,
                        onClick = { onToggleLoop(bars) },
                        modifier = Modifier.weight(1f),
                    )
                }
                HardwarePad(
                    label = "SLIP",
                    active = state.slip,
                    activeColor = accent,
                    enabled = hasTrack,
                    onClick = onToggleSlip,
                    modifier = Modifier.weight(0.9f),
                )
            }
        }

        // Row 2: ROLL Stutter hold pads (1/2, 1/4, 1/8, 1/16)
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(
                text = "ROLL STUTTER (HOLD)",
                style = NqTextStyles.HardwareLabel,
                color = NqColors.TextSecondary,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                ROLL_PAD_OPTIONS.forEach { (label, beats) ->
                    val active = state.fx.roll && state.fx.rollBeats == beats
                    val latestRollHold by rememberUpdatedState(onRollHold)
                    val bgColor by animateColorAsState(
                        targetValue = if (active) NqColors.HotPink.copy(alpha = 0.25f) else NqColors.SurfaceOverlay,
                        label = "rollBg",
                    )
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .height(42.dp)
                            .clip(RoundedCornerShape(7.dp))
                            .background(bgColor)
                            .border(
                                width = 1.dp,
                                color = if (active) NqColors.HotPink else NqColors.BorderStrong,
                                shape = RoundedCornerShape(7.dp),
                            )
                            .pointerInput(state.id, beats, hasTrack) {
                                if (!hasTrack) return@pointerInput
                                awaitEachGesture {
                                    awaitFirstDown(requireUnconsumed = false)
                                    latestRollHold(beats, true)
                                    waitForUpOrCancellation()
                                    latestRollHold(beats, false)
                                }
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = label,
                            style = NqTextStyles.PadLabel,
                            color = if (active) NqColors.HotPink else if (hasTrack) NqColors.TextPrimary else NqColors.TextMuted,
                        )
                    }
                }
            }
        }

        // Row 3: HOT CUES (IN, DROP, PEAK, OUT - tap to jump/set, long-press to clear)
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(
                text = "HOT CUES (TAP JUMP/SET  -  HOLD CLEAR)",
                style = NqTextStyles.HardwareLabel,
                color = NqColors.TextSecondary,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                NqColors.HotCueLabels.forEachIndexed { idx, label ->
                    val cueSec = state.hotCues.getOrNull(idx)
                    val cueColor = NqColors.HotCueColors[idx]
                    val isSet = cueSec != null
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .height(44.dp)
                            .clip(RoundedCornerShape(7.dp))
                            .background(if (isSet) cueColor.copy(alpha = 0.20f) else NqColors.SurfaceOverlay)
                            .border(
                                width = if (isSet) 1.5.dp else 1.dp,
                                color = if (isSet) cueColor else NqColors.BorderStrong,
                                shape = RoundedCornerShape(7.dp),
                            )
                            .combinedClickable(
                                enabled = hasTrack,
                                onClick = { onTriggerHotCue(idx) },
                                onLongClick = { onClearHotCue(idx) },
                            ),
                        contentAlignment = Alignment.Center,
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(
                                text = label,
                                style = NqTextStyles.PadLabel,
                                color = if (isSet) cueColor else if (hasTrack) NqColors.TextSecondary else NqColors.TextMuted,
                                fontSize = 10.sp,
                            )
                            Text(
                                text = if (cueSec != null) formatTimeShort(cueSec) else "SET",
                                style = NqTextStyles.MonoReadout,
                                color = if (isSet) NqColors.TextPrimary else NqColors.TextMuted,
                                fontSize = 9.sp,
                            )
                        }
                    }
                }
            }
        }

        // Row 4: 4-STEM Isolator row (AUTO, FULL, DRUMS, BASS, VOX, INST)
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(
                text = "STEM ISOLATOR",
                style = NqTextStyles.HardwareLabel,
                color = NqColors.TextSecondary,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                StemMode.entries.forEach { mode ->
                    val active = state.stem == mode
                    val stemColor = if (mode == StemMode.AUTO) NqColors.Purple else accent
                    HardwarePad(
                        label = mode.name,
                        active = active,
                        activeColor = stemColor,
                        enabled = true,
                        onClick = { onStemSelect(mode) },
                        modifier = Modifier.weight(1f),
                        padHeight = 36.dp,
                        contentPadding = PaddingValues(horizontal = 2.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun HardwarePad(
    label: String,
    active: Boolean,
    activeColor: Color,
    enabled: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    padHeight: androidx.compose.ui.unit.Dp = 40.dp,
    contentPadding: PaddingValues = PaddingValues(horizontal = 6.dp),
) {
    val bgColor by animateColorAsState(
        targetValue = if (active) activeColor.copy(alpha = 0.22f) else NqColors.SurfaceOverlay,
        label = "padBg",
    )
    Box(
        modifier = modifier
            .height(padHeight)
            .clip(RoundedCornerShape(7.dp))
            .background(bgColor)
            .border(
                width = if (active) 1.5.dp else 1.dp,
                color = if (active) activeColor else NqColors.BorderStrong,
                shape = RoundedCornerShape(7.dp),
            )
            .clickable(enabled = enabled, onClick = onClick)
            .padding(contentPadding),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            style = NqTextStyles.PadLabel,
            color = when {
                active -> activeColor
                enabled -> NqColors.TextPrimary
                else -> NqColors.TextMuted
            },
            fontSize = 10.sp,
            maxLines = 1,
        )
    }
}

private fun formatTime(seconds: Float): String {
    val safe = max(0f, seconds)
    val mins = (safe / 60f).toInt()
    val secs = (safe % 60f).toInt()
    val tenths = ((safe * 10f).toInt()) % 10
    return String.format(Locale.US, "%02d:%02d.%d", mins, secs, tenths)
}

private fun formatTimeShort(seconds: Float): String {
    val safe = max(0f, seconds)
    val mins = (safe / 60f).toInt()
    val secs = (safe % 60f).toInt()
    return String.format(Locale.US, "%d:%02d", mins, secs)
}
