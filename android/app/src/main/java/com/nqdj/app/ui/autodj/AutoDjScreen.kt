package com.nqdj.app.ui.autodj

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material.icons.rounded.KeyboardArrowUp
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Shuffle
import androidx.compose.material.icons.rounded.VerticalAlignTop
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.nqdj.app.model.AiDecision
import com.nqdj.app.model.AvatarState
import com.nqdj.app.model.DeckState
import com.nqdj.app.model.MixStyle
import com.nqdj.app.model.Track
import com.nqdj.app.model.Vibe
import com.nqdj.app.model.VuLevels
import com.nqdj.app.ui.components.NqAvatarFullBooth
import com.nqdj.app.ui.theme.NqColors
import com.nqdj.app.ui.theme.NqTextStyles
import com.nqdj.app.vm.QueuedTrackItem
import kotlin.math.roundToInt

@Composable
fun AutoDjScreen(
    autoDjEnabled: Boolean,
    vibe: Vibe,
    mixStyle: MixStyle,
    transitionProgress: Float?,
    deckA: DeckState,
    deckB: DeckState,
    queuedTracks: List<QueuedTrackItem>,
    aiDecisions: List<AiDecision>,
    serverOnline: Boolean,
    onToggleAutoDj: (Boolean) -> Unit,
    onSelectVibe: (Vibe) -> Unit,
    onSelectMixStyle: (MixStyle) -> Unit,
    onMixNow: (Track?) -> Unit,
    onMoveUp: (Long) -> Unit,
    onMoveDown: (Long) -> Unit,
    onPinNext: (Long) -> Unit,
    onRemoveFromQueue: (Long) -> Unit,
    onReoptimizeQueue: () -> Unit,
    modifier: Modifier = Modifier,
    avatarState: AvatarState = AvatarState(),
    masterBpm: Float = 120f,
    crossfader: Float = 0.5f,
    vuLevels: VuLevels = VuLevels(),
    onAskDj: (String) -> Unit = {},
) {
    LazyColumn(
        modifier = modifier
            .fillMaxSize()
            .background(NqColors.ObsidianBg)
            .padding(horizontal = 10.dp),
        contentPadding = PaddingValues(top = 8.dp, bottom = 14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        // 1. Animated NQ DJ Avatar Robot Booth + Speech Bubble + AutoDJ + Mix Now + Ask NQ DJ
        item(key = "booth_card") {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                NqAvatarFullBooth(
                    avatar = avatarState,
                    masterBpm = masterBpm,
                    crossfader = crossfader,
                    vuLevels = vuLevels,
                    autoDjEnabled = autoDjEnabled,
                    onToggleAutoDj = { onToggleAutoDj(!autoDjEnabled) },
                    onAskDj = onAskDj,
                    onMixNow = { onMixNow(null) },
                )

                if (transitionProgress != null) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(10.dp))
                            .background(NqColors.Surface)
                            .border(1.dp, NqColors.DeckBCyan.copy(alpha = 0.45f), RoundedCornerShape(10.dp))
                            .padding(horizontal = 10.dp, vertical = 7.dp),
                        verticalArrangement = Arrangement.spacedBy(5.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "TRANSITIONING (${mixStyle.label}) · ${(transitionProgress * 100).roundToInt()}%",
                                style = NqTextStyles.HardwareLabel,
                                color = NqColors.DeckBCyan,
                            )
                            Text(
                                text = "${deckA.track?.title ?: "A"} ↔ ${deckB.track?.title ?: "B"}",
                                style = NqTextStyles.MonoReadout.copy(fontSize = 10.sp),
                                color = NqColors.TextSecondary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        LinearProgressIndicator(
                            progress = { transitionProgress.coerceIn(0f, 1f) },
                            color = NqColors.DeckBCyan,
                            trackColor = NqColors.SurfaceOverlay,
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(5.dp)
                                .clip(RoundedCornerShape(3.dp)),
                        )
                    }
                }
            }
        }

        // 2. Segmented Vibe & Transition Style Selectors
        item(key = "vibe_style_selectors") {
            VibeAndStyleCard(
                selectedVibe = vibe,
                selectedStyle = mixStyle,
                onSelectVibe = onSelectVibe,
                onSelectMixStyle = onSelectMixStyle,
            )
        }

        // 3. Interactive Up Next Queue Header
        item(key = "queue_header") {
            QueueHeaderCard(
                count = queuedTracks.count { !it.queueItem.played },
                onReoptimize = onReoptimizeQueue,
            )
        }

        if (queuedTracks.isEmpty()) {
            item(key = "queue_empty") {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(12.dp))
                        .background(NqColors.Surface)
                        .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(12.dp))
                        .padding(16.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = "Queue is empty. Tap +Q in Crates to build your set.",
                        style = NqTextStyles.MonoReadout,
                        color = NqColors.TextSecondary,
                    )
                }
            }
        } else {
            itemsIndexed(
                items = queuedTracks,
                key = { _, item -> "q_${item.track.id}_${item.queueItem.pos}" },
            ) { index, item ->
                QueueTrackRow(
                    index = index,
                    totalCount = queuedTracks.size,
                    item = item,
                    onMoveUp = { onMoveUp(item.track.id) },
                    onMoveDown = { onMoveDown(item.track.id) },
                    onPinNext = { onPinNext(item.track.id) },
                    onMixNow = { onMixNow(item.track) },
                    onRemove = { onRemoveFromQueue(item.track.id) },
                )
            }
        }

        // 4. Recent AI Brain Decision Log Feed
        item(key = "ai_log_card") {
            AiDecisionLogCard(decisions = aiDecisions)
        }
    }
}

@Composable
private fun VibeAndStyleCard(
    selectedVibe: Vibe,
    selectedStyle: MixStyle,
    onSelectVibe: (Vibe) -> Unit,
    onSelectMixStyle: (MixStyle) -> Unit,
) {
    val styleOptions = listOf(
        MixStyle.AUTO,
        MixStyle.SMART_TRANSITION,
        MixStyle.SMART_FADE,
        MixStyle.LONG_BLEND,
        MixStyle.FILTER_FADE,
        MixStyle.QUICK_CUT,
        MixStyle.ECHO_OUT,
        MixStyle.WASH_OUT,
        MixStyle.LOOP_ROLL,
        MixStyle.BRAKE,
    )

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(12.dp))
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text(
            text = "SET VIBE",
            style = NqTextStyles.HardwareLabel,
            color = NqColors.TextSecondary,
        )

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Vibe.entries.forEach { item ->
                val active = item == selectedVibe
                val shortLabel = when (item) {
                    Vibe.WARM_UP -> "WARM"
                    Vibe.COOL_DOWN -> "COOL"
                    else -> item.label
                }
                SegmentedChip(
                    label = shortLabel,
                    active = active,
                    accent = NqColors.NeonGreen,
                    onClick = { onSelectVibe(item) },
                    modifier = Modifier.weight(1f),
                )
            }
        }

        Text(
            text = "TRANSITION STYLE",
            style = NqTextStyles.HardwareLabel,
            color = NqColors.TextSecondary,
        )

        Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
            styleOptions.chunked(5).forEach { rowItems ->
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    rowItems.forEach { style ->
                        val shortLabel = when (style) {
                            MixStyle.SMART_TRANSITION -> "SMART"
                            MixStyle.SMART_FADE -> "S.FADE"
                            else -> style.label
                        }
                        SegmentedChip(
                            label = shortLabel,
                            active = style == selectedStyle,
                            accent = NqColors.DeckBCyan,
                            onClick = { onSelectMixStyle(style) },
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SegmentedChip(
    label: String,
    active: Boolean,
    accent: Color,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(7.dp))
            .background(if (active) accent.copy(alpha = 0.22f) else NqColors.SurfaceElevated)
            .border(
                width = 1.dp,
                color = if (active) accent else NqColors.BorderSubtle,
                shape = RoundedCornerShape(7.dp),
            )
            .clickable(onClick = onClick)
            .padding(horizontal = 4.dp, vertical = 7.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            style = NqTextStyles.HardwareLabel.copy(fontSize = 9.sp),
            color = if (active) accent else NqColors.TextSecondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun QueueHeaderCard(
    count: Int,
    onReoptimize: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(NqColors.SurfaceElevated)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(10.dp))
            .padding(horizontal = 10.dp, vertical = 8.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text(
                text = "UP NEXT QUEUE",
                style = NqTextStyles.PadLabel,
                color = NqColors.TextPrimary,
            )
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(5.dp))
                    .background(NqColors.Purple.copy(alpha = 0.22f))
                    .padding(horizontal = 6.dp, vertical = 1.dp),
            ) {
                Text(
                    text = "$count",
                    style = NqTextStyles.MonoReadout,
                    color = NqColors.Purple,
                )
            }
        }

        Row(
            modifier = Modifier
                .clip(RoundedCornerShape(7.dp))
                .background(NqColors.SurfaceOverlay)
                .border(1.dp, NqColors.DeckBCyan.copy(alpha = 0.5f), RoundedCornerShape(7.dp))
                .clickable(onClick = onReoptimize)
                .padding(horizontal = 9.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.Shuffle,
                contentDescription = "Re-optimize queue",
                tint = NqColors.DeckBCyan,
                modifier = Modifier.size(14.dp),
            )
            Text(
                text = "RE-OPTIMIZE",
                style = NqTextStyles.HardwareLabel,
                color = NqColors.DeckBCyan,
            )
        }
    }
}

@Composable
private fun QueueTrackRow(
    index: Int,
    totalCount: Int,
    item: QueuedTrackItem,
    onMoveUp: () -> Unit,
    onMoveDown: () -> Unit,
    onPinNext: () -> Unit,
    onMixNow: () -> Unit,
    onRemove: () -> Unit,
) {
    val track = item.track
    val played = item.queueItem.played

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(if (played) NqColors.ObsidianBg else NqColors.Surface)
            .border(
                1.dp,
                if (index == 0 && !played) NqColors.NeonGreen.copy(alpha = 0.5f) else NqColors.BorderSubtle,
                RoundedCornerShape(10.dp),
            )
            .padding(horizontal = 8.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Box(
            modifier = Modifier
                .size(24.dp)
                .clip(RoundedCornerShape(6.dp))
                .background(NqColors.SurfaceElevated),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = if (played) "OK" else "${index + 1}",
                style = NqTextStyles.MonoReadout.copy(fontSize = 10.sp),
                color = if (index == 0 && !played) NqColors.NeonGreen else NqColors.TextSecondary,
            )
        }

        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = track.title,
                style = NqTextStyles.PadLabel.copy(fontSize = 12.sp, fontWeight = FontWeight.SemiBold),
                color = if (played) NqColors.TextMuted else NqColors.TextPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = "${track.artist} · ${track.camelot} · ${track.bpm.roundToInt()} BPM",
                style = NqTextStyles.MonoReadout.copy(fontSize = 10.sp),
                color = NqColors.TextSecondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }

        IconButton(
            onClick = onMoveUp,
            enabled = index > 0,
            modifier = Modifier.size(28.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.KeyboardArrowUp,
                contentDescription = "Move Up",
                tint = if (index > 0) NqColors.TextPrimary else NqColors.TextMuted,
                modifier = Modifier.size(18.dp),
            )
        }

        IconButton(
            onClick = onMoveDown,
            enabled = index < totalCount - 1,
            modifier = Modifier.size(28.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.KeyboardArrowDown,
                contentDescription = "Move Down",
                tint = if (index < totalCount - 1) NqColors.TextPrimary else NqColors.TextMuted,
                modifier = Modifier.size(18.dp),
            )
        }

        IconButton(
            onClick = onPinNext,
            modifier = Modifier.size(28.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.VerticalAlignTop,
                contentDescription = "Pin Next",
                tint = NqColors.Purple,
                modifier = Modifier.size(16.dp),
            )
        }

        IconButton(
            onClick = onMixNow,
            modifier = Modifier.size(28.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.PlayArrow,
                contentDescription = "Mix Now",
                tint = NqColors.NeonGreen,
                modifier = Modifier.size(18.dp),
            )
        }

        IconButton(
            onClick = onRemove,
            modifier = Modifier.size(28.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.Close,
                contentDescription = "Remove",
                tint = NqColors.HotPink,
                modifier = Modifier.size(15.dp),
            )
        }
    }
}

@Composable
private fun AiDecisionLogCard(
    decisions: List<AiDecision>,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(12.dp))
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text(
            text = "AI BRAIN DECISION LOG",
            style = NqTextStyles.HardwareLabel,
            color = NqColors.TextSecondary,
        )

        if (decisions.isEmpty()) {
            Text(
                text = "No AI decisions yet. Enable AutoDJ, change vibe, or trigger Mix Now to inspect reasoning.",
                style = NqTextStyles.MonoReadout,
                color = NqColors.TextMuted,
            )
        } else {
            decisions.take(12).forEach { entry ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .background(NqColors.SurfaceElevated)
                        .padding(horizontal = 8.dp, vertical = 6.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.Top,
                ) {
                    Text(
                        text = entry.ts.ifBlank { "--:--" },
                        style = NqTextStyles.MonoReadout.copy(fontSize = 10.sp),
                        color = NqColors.TextMuted,
                    )
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(4.dp))
                            .background(NqColors.DeckBCyan.copy(alpha = 0.16f))
                            .padding(horizontal = 5.dp, vertical = 1.dp),
                    ) {
                        Text(
                            text = entry.kind.uppercase(),
                            style = NqTextStyles.HardwareLabel.copy(fontSize = 9.sp),
                            color = NqColors.DeckBCyan,
                        )
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        if (entry.answer.isNotBlank()) {
                            Text(
                                text = entry.answer,
                                style = NqTextStyles.PadLabel.copy(fontSize = 11.sp),
                                color = NqColors.TextPrimary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        if (entry.reason.isNotBlank()) {
                            Text(
                                text = entry.reason,
                                style = NqTextStyles.MonoReadout.copy(fontSize = 10.sp),
                                color = NqColors.TextSecondary,
                            )
                        }
                    }
                }
            }
        }
    }
}
