package com.nqdj.app.ui.mixer

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.nqdj.app.model.DeckId
import com.nqdj.app.model.DeckState
import com.nqdj.app.model.EqState
import com.nqdj.app.model.VuLevels
import com.nqdj.app.ui.components.RotaryKnob
import com.nqdj.app.ui.components.StereoVuMeter
import com.nqdj.app.ui.components.VuMeterBar
import com.nqdj.app.ui.theme.NqColors
import com.nqdj.app.ui.theme.NqTextStyles
import com.nqdj.app.ui.theme.deckAccentColor
import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * Dual-channel club DJ mixer console:
 * - Channel strips for Deck A (Amber) and Deck B (Cyan) with GAIN, HI, MID, LOW, FILTER RotaryKnobs
 * - 6 Performance FX Pads per channel (ECHO, FREEZE, WASH, SWEEP, ROLL hold, BRAKE)
 * - Vertical Channel Faders + Center Stereo VU Meter + Master Volume knob
 * - Wide tactile Horizontal Crossfader with double-tap center reset
 */
@Composable
fun MixerScreen(
    deckA: DeckState,
    deckB: DeckState,
    crossfader: Float,
    masterVolume: Float,
    vuLevels: VuLevels,
    onGainChange: (DeckId, Float) -> Unit,
    onEqChange: (DeckId, EqState) -> Unit,
    onFilterChange: (DeckId, Float) -> Unit,
    onVolumeChange: (DeckId, Float) -> Unit,
    onCrossfaderChange: (Float) -> Unit,
    onMasterVolumeChange: (Float) -> Unit,
    onToggleFxEcho: (DeckId, Boolean) -> Unit,
    onToggleFxFreeze: (DeckId, Boolean) -> Unit,
    onToggleFxWash: (DeckId, Boolean) -> Unit,
    onToggleFxSweep: (DeckId, Boolean) -> Unit,
    onFxRollHold: (DeckId, Boolean) -> Unit,
    onTriggerBrake: (DeckId) -> Unit,
    onTriggerSampler: (String) -> Unit = {},
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .fillMaxSize()
            .background(NqColors.ObsidianBg)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 8.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        // Top Dual-Channel Knobs + FX Grid
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            ChannelStripTopCard(
                state = deckA,
                onGainChange = { onGainChange(DeckId.A, it) },
                onEqChange = { onEqChange(DeckId.A, it) },
                onFilterChange = { onFilterChange(DeckId.A, it) },
                onToggleFxEcho = { onToggleFxEcho(DeckId.A, it) },
                onToggleFxFreeze = { onToggleFxFreeze(DeckId.A, it) },
                onToggleFxWash = { onToggleFxWash(DeckId.A, it) },
                onToggleFxSweep = { onToggleFxSweep(DeckId.A, it) },
                onFxRollHold = { onFxRollHold(DeckId.A, it) },
                onTriggerBrake = { onTriggerBrake(DeckId.A) },
                modifier = Modifier.weight(1f),
            )

            ChannelStripTopCard(
                state = deckB,
                onGainChange = { onGainChange(DeckId.B, it) },
                onEqChange = { onEqChange(DeckId.B, it) },
                onFilterChange = { onFilterChange(DeckId.B, it) },
                onToggleFxEcho = { onToggleFxEcho(DeckId.B, it) },
                onToggleFxFreeze = { onToggleFxFreeze(DeckId.B, it) },
                onToggleFxWash = { onToggleFxWash(DeckId.B, it) },
                onToggleFxSweep = { onToggleFxSweep(DeckId.B, it) },
                onFxRollHold = { onFxRollHold(DeckId.B, it) },
                onTriggerBrake = { onTriggerBrake(DeckId.B) },
                modifier = Modifier.weight(1f),
            )
        }

        // Middle Fader & Center Stereo VU Bay
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .background(NqColors.Surface)
                .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(12.dp))
                .padding(horizontal = 10.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            // Deck A Vertical Fader + Channel VU
            Row(
                modifier = Modifier.weight(1f),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                VerticalChannelFader(
                    label = "CH A",
                    value = deckA.volume,
                    accentColor = NqColors.DeckAAmber,
                    onValueChange = { onVolumeChange(DeckId.A, it) },
                    modifier = Modifier.height(156.dp),
                )
                VuMeterBar(
                    level = vuLevels.deckA,
                    vertical = true,
                    segmentCount = 16,
                    modifier = Modifier
                        .width(8.dp)
                        .height(136.dp),
                )
            }

            // Center Stereo VU Meter + Master Volume Knob
            Column(
                modifier = Modifier
                    .width(96.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(NqColors.SurfaceElevated)
                    .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(8.dp))
                    .padding(vertical = 8.dp, horizontal = 6.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                StereoVuMeter(
                    vuLevels = vuLevels,
                    modifier = Modifier.height(104.dp),
                )
                RotaryKnob(
                    label = "MASTER",
                    value = masterVolume,
                    onValueChange = onMasterVolumeChange,
                    valueRange = 0f..1f,
                    defaultValue = 0.9f,
                    accentColor = NqColors.NeonGreen,
                    knobSize = 44.dp,
                )
            }

            // Deck B Channel VU + Vertical Fader
            Row(
                modifier = Modifier.weight(1f),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                VuMeterBar(
                    level = vuLevels.deckB,
                    vertical = true,
                    segmentCount = 16,
                    modifier = Modifier
                        .width(8.dp)
                        .height(136.dp),
                )
                VerticalChannelFader(
                    label = "CH B",
                    value = deckB.volume,
                    accentColor = NqColors.DeckBCyan,
                    onValueChange = { onVolumeChange(DeckId.B, it) },
                    modifier = Modifier.height(156.dp),
                )
            }
        }

        // Club DJ Sampler FX Strip (synthesized on-device)
        SamplerFxStrip(
            onTriggerSampler = onTriggerSampler,
        )

        // Bottom Wide Horizontal Crossfader
        HorizontalCrossfaderCard(
            crossfader = crossfader,
            onCrossfaderChange = onCrossfaderChange,
        )
    }
}

@Composable
private fun SamplerFxStrip(
    onTriggerSampler: (String) -> Unit,
) {
    val pads = listOf(
        Triple("HORN", "AIR HORN", NqColors.DeckAAmber),
        Triple("SIREN", "SIREN", NqColors.HotPink),
        Triple("REWIND", "REWIND", NqColors.DeckBCyan),
        Triple("DROP", "SUB DROP", NqColors.NeonGreen),
    )
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(10.dp))
            .padding(horizontal = 8.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = "SFX",
            style = NqTextStyles.HardwareLabel.copy(fontSize = 10.sp),
            color = NqColors.TextSecondary,
            modifier = Modifier.padding(end = 2.dp),
        )
        pads.forEach { (id, label, accent) ->
            Box(
                modifier = Modifier
                    .weight(1f)
                    .height(34.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(accent.copy(alpha = 0.14f))
                    .border(1.dp, accent.copy(alpha = 0.55f), RoundedCornerShape(8.dp))
                    .clickable { onTriggerSampler(id) },
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = label,
                    style = NqTextStyles.PadLabel.copy(fontSize = 10.sp),
                    color = accent,
                    maxLines = 1,
                )
            }
        }
    }
}

@Composable
private fun ChannelStripTopCard(
    state: DeckState,
    onGainChange: (Float) -> Unit,
    onEqChange: (EqState) -> Unit,
    onFilterChange: (Float) -> Unit,
    onToggleFxEcho: (Boolean) -> Unit,
    onToggleFxFreeze: (Boolean) -> Unit,
    onToggleFxWash: (Boolean) -> Unit,
    onToggleFxSweep: (Boolean) -> Unit,
    onFxRollHold: (Boolean) -> Unit,
    onTriggerBrake: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val accent = deckAccentColor(state.id)

    Column(
        modifier = modifier
            .clip(RoundedCornerShape(12.dp))
            .background(NqColors.Surface)
            .border(
                width = 1.dp,
                color = if (state.playing) accent.copy(alpha = 0.45f) else NqColors.BorderSubtle,
                shape = RoundedCornerShape(12.dp),
            )
            .padding(8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // Channel Header
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "DECK ${state.id.name}",
                style = NqTextStyles.PadLabel,
                color = accent,
                fontSize = 11.sp,
            )
            Text(
                text = state.stem.name,
                style = NqTextStyles.HardwareLabel,
                color = if (state.stem.name == "AUTO") NqColors.Purple else NqColors.TextSecondary,
                fontSize = 9.sp,
            )
        }

        // GAIN + FILTER row
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceEvenly,
        ) {
            RotaryKnob(
                label = "GAIN",
                value = state.gain,
                onValueChange = onGainChange,
                valueRange = 0f..1.5f,
                defaultValue = 1f,
                accentColor = accent,
                knobSize = 44.dp,
            )
            RotaryKnob(
                label = "FILTER",
                value = state.filter,
                onValueChange = onFilterChange,
                valueRange = -1f..1f,
                defaultValue = 0f,
                accentColor = NqColors.Purple,
                knobSize = 44.dp,
                valueFormatter = { formatFilterReadout(it) },
            )
        }

        // 3-Band EQ: HI, MID, LOW
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            RotaryKnob(
                label = "HI",
                value = state.eq.high,
                onValueChange = { onEqChange(state.eq.copy(high = it)) },
                valueRange = -1f..1f,
                defaultValue = 0f,
                accentColor = accent,
                knobSize = 40.dp,
            )
            RotaryKnob(
                label = "MID",
                value = state.eq.mid,
                onValueChange = { onEqChange(state.eq.copy(mid = it)) },
                valueRange = -1f..1f,
                defaultValue = 0f,
                accentColor = accent,
                knobSize = 40.dp,
            )
            RotaryKnob(
                label = "LOW",
                value = state.eq.low,
                onValueChange = { onEqChange(state.eq.copy(low = it)) },
                valueRange = -1f..1f,
                defaultValue = 0f,
                accentColor = accent,
                knobSize = 40.dp,
            )
        }

        // 6 Performance FX Pads (ECHO, FREEZE, WASH, SWEEP, ROLL, BRAKE) in 2x3 grid
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(8.dp))
                .background(NqColors.SurfaceElevated)
                .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(8.dp))
                .padding(6.dp),
            verticalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Text(
                text = "FX RACK",
                style = NqTextStyles.HardwareLabel,
                color = NqColors.TextMuted,
                fontSize = 9.sp,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                FxTogglePad(
                    label = "ECHO",
                    active = state.fx.echo,
                    activeColor = accent,
                    onClick = { onToggleFxEcho(!state.fx.echo) },
                    modifier = Modifier.weight(1f),
                )
                FxTogglePad(
                    label = "FREEZE",
                    active = state.fx.freeze,
                    activeColor = NqColors.DeckBCyan,
                    onClick = { onToggleFxFreeze(!state.fx.freeze) },
                    modifier = Modifier.weight(1f),
                )
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                FxTogglePad(
                    label = "WASH",
                    active = state.fx.wash,
                    activeColor = NqColors.Purple,
                    onClick = { onToggleFxWash(!state.fx.wash) },
                    modifier = Modifier.weight(1f),
                )
                FxTogglePad(
                    label = "SWEEP",
                    active = state.fx.sweep,
                    activeColor = NqColors.NeonGreen,
                    onClick = { onToggleFxSweep(!state.fx.sweep) },
                    modifier = Modifier.weight(1f),
                )
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                FxHoldPad(
                    label = "ROLL",
                    active = state.fx.roll,
                    activeColor = NqColors.HotPink,
                    onHoldChange = onFxRollHold,
                    modifier = Modifier.weight(1f),
                )
                FxTogglePad(
                    label = "BRAKE",
                    active = false,
                    activeColor = NqColors.HotPink,
                    onClick = onTriggerBrake,
                    modifier = Modifier.weight(1f),
                )
            }
        }
    }
}

@Composable
private fun FxTogglePad(
    label: String,
    active: Boolean,
    activeColor: Color,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val bg by animateColorAsState(
        targetValue = if (active) activeColor.copy(alpha = 0.24f) else NqColors.SurfaceOverlay,
        label = "fxPadBg",
    )
    Box(
        modifier = modifier
            .height(38.dp)
            .clip(RoundedCornerShape(6.dp))
            .background(bg)
            .border(
                width = if (active) 1.5.dp else 1.dp,
                color = if (active) activeColor else NqColors.BorderStrong,
                shape = RoundedCornerShape(6.dp),
            )
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            style = NqTextStyles.PadLabel,
            color = if (active) activeColor else NqColors.TextPrimary,
            fontSize = 9.sp,
            maxLines = 1,
        )
    }
}

@Composable
private fun FxHoldPad(
    label: String,
    active: Boolean,
    activeColor: Color,
    onHoldChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
) {
    val latestOnHold by rememberUpdatedState(onHoldChange)
    val bg by animateColorAsState(
        targetValue = if (active) activeColor.copy(alpha = 0.26f) else NqColors.SurfaceOverlay,
        label = "fxHoldBg",
    )
    Box(
        modifier = modifier
            .height(38.dp)
            .clip(RoundedCornerShape(6.dp))
            .background(bg)
            .border(
                width = if (active) 1.5.dp else 1.dp,
                color = if (active) activeColor else NqColors.BorderStrong,
                shape = RoundedCornerShape(6.dp),
            )
            .pointerInput(Unit) {
                awaitEachGesture {
                    awaitFirstDown(requireUnconsumed = false)
                    latestOnHold(true)
                    waitForUpOrCancellation()
                    latestOnHold(false)
                }
            },
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            style = NqTextStyles.PadLabel,
            color = if (active) activeColor else NqColors.TextPrimary,
            fontSize = 9.sp,
            maxLines = 1,
        )
    }
}

@Composable
private fun VerticalChannelFader(
    label: String,
    value: Float,
    accentColor: Color,
    onValueChange: (Float) -> Unit,
    modifier: Modifier = Modifier,
) {
    val latestOnChange by rememberUpdatedState(onValueChange)
    val clamped = value.coerceIn(0f, 1f)

    Column(
        modifier = modifier.width(54.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Text(
            text = label,
            style = NqTextStyles.HardwareLabel,
            color = accentColor,
            fontSize = 9.sp,
        )

        Canvas(
            modifier = Modifier
                .weight(1f)
                .width(46.dp)
                .pointerInput(Unit) {
                    detectTapGestures(
                        onDoubleTap = { latestOnChange(1f) },
                        onTap = { offset ->
                            val usable = (size.height - 24f).coerceAtLeast(1f)
                            val y = (offset.y - 12f).coerceIn(0f, usable)
                            latestOnChange(1f - y / usable)
                        },
                    )
                }
                .pointerInput(Unit) {
                    detectVerticalDragGestures { change, _ ->
                        change.consume()
                        val usable = (size.height - 24f).coerceAtLeast(1f)
                        val y = (change.position.y - 12f).coerceIn(0f, usable)
                        latestOnChange(1f - y / usable)
                    }
                },
        ) {
            val w = size.width
            val h = size.height
            val capH = 24.dp.toPx()
            val capW = 36.dp.toPx()
            val trackW = 5.dp.toPx()
            val padY = capH / 2f
            val trackH = (h - capH).coerceAtLeast(1f)
            val centerX = w / 2f

            // Tick marks
            for (i in 0..8) {
                val ty = padY + (i / 8f) * trackH
                val tickLen = if (i % 2 == 0) 11.dp.toPx() else 7.dp.toPx()
                drawLine(
                    color = NqColors.BorderStrong,
                    start = Offset(centerX - tickLen, ty),
                    end = Offset(centerX + tickLen, ty),
                    strokeWidth = 1.dp.toPx(),
                )
            }

            // Track slot
            drawRoundRect(
                color = NqColors.ObsidianBg,
                topLeft = Offset(centerX - trackW / 2f, padY),
                size = Size(trackW, trackH),
                cornerRadius = CornerRadius(3f, 3f),
            )

            // Active fill from bottom
            val knobY = padY + (1f - clamped) * trackH
            drawRoundRect(
                color = accentColor.copy(alpha = 0.85f),
                topLeft = Offset(centerX - trackW / 2f, knobY),
                size = Size(trackW, (padY + trackH) - knobY),
                cornerRadius = CornerRadius(3f, 3f),
            )

            // Tactile metallic fader cap
            val capLeft = centerX - capW / 2f
            val capTop = knobY - capH / 2f
            drawRoundRect(
                brush = Brush.verticalGradient(
                    colors = listOf(Color(0xFF344152), Color(0xFF171E28)),
                    startY = capTop,
                    endY = capTop + capH,
                ),
                topLeft = Offset(capLeft, capTop),
                size = Size(capW, capH),
                cornerRadius = CornerRadius(6f, 6f),
            )
            drawLine(
                color = accentColor,
                start = Offset(capLeft + 4f, knobY),
                end = Offset(capLeft + capW - 4f, knobY),
                strokeWidth = 2.5.dp.toPx(),
            )
        }

        Text(
            text = "${(clamped * 100f).roundToInt()}%",
            style = NqTextStyles.MonoReadout,
            color = NqColors.TextSecondary,
            fontSize = 9.sp,
        )
    }
}

@Composable
private fun HorizontalCrossfaderCard(
    crossfader: Float,
    onCrossfaderChange: (Float) -> Unit,
) {
    val latestOnChange by rememberUpdatedState(onCrossfaderChange)
    val clamped = crossfader.coerceIn(0f, 1f)

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(12.dp))
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "A",
                style = NqTextStyles.PadLabel,
                color = NqColors.DeckAAmber,
            )
            val xfText = when {
                abs(clamped - 0.5f) < 0.04f -> "CROSSFADER  -  CENTER"
                clamped < 0.5f -> String.format(Locale.US, "CROSSFADER  -  A %d%%", ((1f - clamped) * 100f).roundToInt())
                else -> String.format(Locale.US, "CROSSFADER  -  B %d%%", (clamped * 100f).roundToInt())
            }
            Text(
                text = xfText,
                style = NqTextStyles.HardwareLabel,
                color = NqColors.TextSecondary,
            )
            Text(
                text = "B",
                style = NqTextStyles.PadLabel,
                color = NqColors.DeckBCyan,
            )
        }

        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(48.dp)
                .pointerInput(Unit) {
                    detectTapGestures(
                        onDoubleTap = { latestOnChange(0.5f) },
                        onTap = { offset ->
                            val capW = 34.dp.toPx()
                            val usable = (size.width - capW).coerceAtLeast(1f)
                            val x = (offset.x - capW / 2f).coerceIn(0f, usable)
                            latestOnChange(x / usable)
                        },
                    )
                }
                .pointerInput(Unit) {
                    detectHorizontalDragGestures { change, _ ->
                        change.consume()
                        val capW = 34.dp.toPx()
                        val usable = (size.width - capW).coerceAtLeast(1f)
                        val x = (change.position.x - capW / 2f).coerceIn(0f, usable)
                        latestOnChange(x / usable)
                    }
                },
        ) {
            val w = size.width
            val h = size.height
            val capW = 34.dp.toPx()
            val capH = 38.dp.toPx()
            val trackH = 6.dp.toPx()
            val padX = capW / 2f
            val trackW = (w - capW).coerceAtLeast(1f)
            val centerY = h / 2f

            // Scale tick marks
            for (i in 0..10) {
                val tx = padX + (i / 10f) * trackW
                val isCenter = i == 5
                val tickH = if (isCenter) 14.dp.toPx() else 8.dp.toPx()
                drawLine(
                    color = if (isCenter) NqColors.TextSecondary else NqColors.BorderStrong,
                    start = Offset(tx, centerY - tickH),
                    end = Offset(tx, centerY + tickH),
                    strokeWidth = if (isCenter) 2.dp.toPx() else 1.dp.toPx(),
                )
            }

            // Rail background
            drawRoundRect(
                color = NqColors.ObsidianBg,
                topLeft = Offset(padX, centerY - trackH / 2f),
                size = Size(trackW, trackH),
                cornerRadius = CornerRadius(4f, 4f),
            )

            // Gradient rail showing A (Amber) to B (Cyan)
            drawRoundRect(
                brush = Brush.horizontalGradient(
                    colors = listOf(
                        NqColors.DeckAAmber.copy(alpha = 0.65f),
                        NqColors.BorderStrong,
                        NqColors.DeckBCyan.copy(alpha = 0.65f),
                    ),
                    startX = padX,
                    endX = padX + trackW,
                ),
                topLeft = Offset(padX, centerY - trackH / 2f),
                size = Size(trackW, trackH),
                cornerRadius = CornerRadius(4f, 4f),
            )

            // Crossfader tactile cap
            val knobX = padX + clamped * trackW
            val capLeft = knobX - capW / 2f
            val capTop = centerY - capH / 2f
            drawRoundRect(
                brush = Brush.verticalGradient(
                    colors = listOf(Color(0xFF3A4658), Color(0xFF161D27)),
                    startY = capTop,
                    endY = capTop + capH,
                ),
                topLeft = Offset(capLeft, capTop),
                size = Size(capW, capH),
                cornerRadius = CornerRadius(7f, 7f),
            )
            val centerGlowColor = when {
                clamped < 0.45f -> NqColors.DeckAAmber
                clamped > 0.55f -> NqColors.DeckBCyan
                else -> Color.White
            }
            drawLine(
                color = centerGlowColor,
                start = Offset(knobX, capTop + 5f),
                end = Offset(knobX, capTop + capH - 5f),
                strokeWidth = 3.dp.toPx(),
            )
        }
    }
}

private fun formatFilterReadout(value: Float): String {
    val pct = (abs(value) * 100f).roundToInt()
    return when {
        pct < 3 -> "FLAT"
        value < 0f -> "LP $pct"
        else -> "HP $pct"
    }
}
