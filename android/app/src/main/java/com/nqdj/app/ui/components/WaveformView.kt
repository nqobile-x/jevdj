package com.nqdj.app.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.nqdj.app.ui.theme.NqColors
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min

/**
 * Dual-layer interactive DJ waveform display:
 * - Top: zoomed scrolling waveform centered on playhead with beat-grid ticks, Hot Cue flags, and active loop overlay.
 * - Bottom: full-track overview bar with playhead cursor and tap/drag-to-seek gestures.
 */
@Composable
fun WaveformView(
    peaks: List<Float>,
    positionSec: Float,
    durationSec: Float,
    bpm: Float,
    hotCues: List<Float?>,
    loopBars: Int?,
    deckColor: Color,
    onSeek: (Float) -> Unit,
    modifier: Modifier = Modifier,
    loading: Boolean = false,
    detailHeight: Dp = 84.dp,
    overviewHeight: Dp = 28.dp,
) {
    val latestDuration by rememberUpdatedState(durationSec)
    val latestPosition by rememberUpdatedState(positionSec)
    val latestOnSeek by rememberUpdatedState(onSeek)
    val textMeasurer = rememberTextMeasurer()

    val windowSec = 16f

    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .background(NqColors.ObsidianBg)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(8.dp))
            .padding(4.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        // Top zoomed scrolling waveform
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(detailHeight)
                .clip(RoundedCornerShape(6.dp))
                .background(NqColors.Surface),
            contentAlignment = Alignment.Center,
        ) {
            Canvas(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(detailHeight)
                    .pointerInput(Unit) {
                        detectHorizontalDragGestures { change, dragAmount ->
                            change.consume()
                            val dur = latestDuration
                            if (dur <= 0f || size.width <= 0) return@detectHorizontalDragGestures
                            val deltaSec = -(dragAmount / size.width.toFloat()) * windowSec
                            val next = (latestPosition + deltaSec).coerceIn(0f, dur)
                            latestOnSeek(next)
                        }
                    },
            ) {
                drawDetailWaveform(
                    peaks = peaks,
                    positionSec = positionSec,
                    durationSec = durationSec,
                    bpm = bpm,
                    hotCues = hotCues,
                    loopBars = loopBars,
                    deckColor = deckColor,
                    windowSec = windowSec,
                    textMeasurer = textMeasurer,
                )
            }

            if (peaks.isEmpty()) {
                Text(
                    text = if (loading) "ANALYZING AUDIO..." else "NO TRACK LOADED",
                    color = NqColors.TextMuted,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.2.sp,
                )
            }
        }

        // Bottom full-track overview seek bar
        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(overviewHeight)
                .clip(RoundedCornerShape(5.dp))
                .background(NqColors.SurfaceElevated)
                .pointerInput(Unit) {
                    detectTapGestures { offset ->
                        val dur = latestDuration
                        if (dur <= 0f || size.width <= 0) return@detectTapGestures
                        val fraction = (offset.x / size.width.toFloat()).coerceIn(0f, 1f)
                        latestOnSeek(fraction * dur)
                    }
                }
                .pointerInput(Unit) {
                    detectHorizontalDragGestures { change, _ ->
                        change.consume()
                        val dur = latestDuration
                        if (dur <= 0f || size.width <= 0) return@detectHorizontalDragGestures
                        val fraction = (change.position.x / size.width.toFloat()).coerceIn(0f, 1f)
                        latestOnSeek(fraction * dur)
                    }
                },
        ) {
            drawOverviewBar(
                peaks = peaks,
                positionSec = positionSec,
                durationSec = durationSec,
                bpm = bpm,
                hotCues = hotCues,
                loopBars = loopBars,
                deckColor = deckColor,
            )
        }
    }
}

private fun DrawScope.drawDetailWaveform(
    peaks: List<Float>,
    positionSec: Float,
    durationSec: Float,
    bpm: Float,
    hotCues: List<Float?>,
    loopBars: Int?,
    deckColor: Color,
    windowSec: Float,
    textMeasurer: TextMeasurer,
) {
    val w = size.width
    val h = size.height
    val midY = h * 0.54f
    val halfWindow = windowSec / 2f
    val startSec = positionSec - halfWindow
    val endSec = positionSec + halfWindow

    // Subtle centerline
    drawLine(
        color = NqColors.BorderSubtle,
        start = Offset(0f, midY),
        end = Offset(w, midY),
        strokeWidth = 1f,
    )

    if (durationSec <= 0f || peaks.isEmpty()) return

    val pxPerSec = w / windowSec

    // Active loop green overlay
    val loopRange = resolveActiveLoopRange(positionSec, durationSec, bpm, loopBars)
    if (loopRange != null) {
        val (lStart, lEnd) = loopRange
        val x1 = ((lStart - startSec) * pxPerSec).coerceIn(0f, w)
        val x2 = ((lEnd - startSec) * pxPerSec).coerceIn(0f, w)
        if (x2 > x1) {
            drawRect(
                color = NqColors.NeonGreen.copy(alpha = 0.16f),
                topLeft = Offset(x1, 0f),
                size = Size(x2 - x1, h),
            )
            drawLine(
                color = NqColors.NeonGreen.copy(alpha = 0.85f),
                start = Offset(x1, 0f),
                end = Offset(x1, h),
                strokeWidth = 2f,
            )
            drawLine(
                color = NqColors.NeonGreen.copy(alpha = 0.85f),
                start = Offset(x2, 0f),
                end = Offset(x2, h),
                strokeWidth = 2f,
            )
        }
    }

    // Beat grid ticks
    if (bpm > 20f) {
        val beatSec = 60f / bpm
        val firstBeatIdx = floor((max(0f, startSec) / beatSec).toDouble()).toInt()
        val lastBeatIdx = floor((min(durationSec, endSec) / beatSec).toDouble()).toInt()
        for (beatIdx in firstBeatIdx..lastBeatIdx) {
            if (beatIdx < 0) continue
            val t = beatIdx * beatSec
            val x = (t - startSec) * pxPerSec
            if (x in 0f..w) {
                val isDownbeat = beatIdx % 4 == 0
                drawLine(
                    color = if (isDownbeat) NqColors.TextSecondary.copy(alpha = 0.35f) else NqColors.BorderStrong.copy(alpha = 0.35f),
                    start = Offset(x, if (isDownbeat) 4f else 12f),
                    end = Offset(x, h - 2f),
                    strokeWidth = if (isDownbeat) 1.5f else 1f,
                )
            }
        }
    }

    // High-detail scrolling waveform bars
    val barStepPx = 3.5f
    val barWidthPx = 2.4f
    val maxAmp = h * 0.40f
    var x = 0f
    while (x < w) {
        val sampleSec = startSec + (x / w) * windowSec
        if (sampleSec in 0f..durationSec) {
            val idxFloat = (sampleSec / durationSec) * (peaks.size - 1)
            val idx0 = floor(idxFloat.toDouble()).toInt().coerceIn(0, peaks.lastIndex)
            val idx1 = min(peaks.lastIndex, idx0 + 1)
            val frac = idxFloat - idx0
            val amp = ((peaks[idx0] * (1f - frac) + peaks[idx1] * frac)).coerceIn(0.04f, 1f)

            val isPlayed = sampleSec < positionSec
            val barColor = when {
                isPlayed -> deckColor.copy(alpha = 0.38f)
                amp > 0.82f -> lerp(deckColor, Color.White, 0.25f)
                else -> deckColor
            }
            val barH = max(3f, amp * maxAmp)
            drawRoundRect(
                color = barColor,
                topLeft = Offset(x, midY - barH),
                size = Size(barWidthPx, barH * 2f),
                cornerRadius = CornerRadius(1.2f, 1.2f),
            )
        }
        x += barStepPx
    }

    // Hot Cue flags
    hotCues.forEachIndexed { idx, cueSec ->
        if (cueSec != null && cueSec in startSec..endSec) {
            val cx = (cueSec - startSec) * pxPerSec
            val cueColor = NqColors.HotCueColors.getOrElse(idx) { NqColors.CueInBlue }
            val label = NqColors.HotCueLabels.getOrElse(idx) { "${idx + 1}" }

            drawLine(
                color = cueColor,
                start = Offset(cx, 0f),
                end = Offset(cx, h),
                strokeWidth = 2f,
            )

            val flagPath = Path().apply {
                moveTo(cx, 0f)
                lineTo(cx + 30f, 0f)
                lineTo(cx + 26f, 15f)
                lineTo(cx, 15f)
                close()
            }
            drawPath(flagPath, color = cueColor)

            val layout = textMeasurer.measure(
                text = label,
                style = TextStyle(
                    color = NqColors.ObsidianBg,
                    fontSize = 8.sp,
                    fontWeight = FontWeight.ExtraBold,
                ),
            )
            drawText(
                textLayoutResult = layout,
                topLeft = Offset(cx + 3f, 2f),
            )
        }
    }

    // Center playhead needle
    val centerX = w / 2f
    drawLine(
        color = deckColor.copy(alpha = 0.35f),
        start = Offset(centerX, 0f),
        end = Offset(centerX, h),
        strokeWidth = 6f,
    )
    drawLine(
        color = Color.White,
        start = Offset(centerX, 0f),
        end = Offset(centerX, h),
        strokeWidth = 2f,
    )
}

private fun DrawScope.drawOverviewBar(
    peaks: List<Float>,
    positionSec: Float,
    durationSec: Float,
    bpm: Float,
    hotCues: List<Float?>,
    loopBars: Int?,
    deckColor: Color,
) {
    val w = size.width
    val h = size.height
    val midY = h / 2f

    if (durationSec <= 0f) return

    val progress = (positionSec / durationSec).coerceIn(0f, 1f)
    val playX = progress * w

    // Active loop span on overview
    val loopRange = resolveActiveLoopRange(positionSec, durationSec, bpm, loopBars)
    if (loopRange != null) {
        val lx1 = (loopRange.first / durationSec).coerceIn(0f, 1f) * w
        val lx2 = (loopRange.second / durationSec).coerceIn(0f, 1f) * w
        if (lx2 > lx1) {
            drawRect(
                color = NqColors.NeonGreen.copy(alpha = 0.25f),
                topLeft = Offset(lx1, 0f),
                size = Size(lx2 - lx1, h),
            )
        }
    }

    // Overview waveform bars
    if (peaks.isNotEmpty()) {
        val barCount = min(peaks.size, max(24, (w / 3f).toInt()))
        val stepW = w / barCount
        val barW = max(1.5f, stepW * 0.72f)
        for (i in 0 until barCount) {
            val peakIdx = ((i.toFloat() / barCount) * peaks.size).toInt().coerceIn(0, peaks.lastIndex)
            val amp = peaks[peakIdx].coerceIn(0.06f, 1f)
            val barH = max(2f, amp * (h * 0.42f))
            val bx = i * stepW
            val color = if (bx <= playX) deckColor.copy(alpha = 0.88f) else deckColor.copy(alpha = 0.32f)
            drawRect(
                color = color,
                topLeft = Offset(bx, midY - barH),
                size = Size(barW, barH * 2f),
            )
        }
    }

    // Hot Cue ticks on overview
    hotCues.forEachIndexed { idx, cueSec ->
        if (cueSec != null) {
            val cx = (cueSec / durationSec).coerceIn(0f, 1f) * w
            val cueColor = NqColors.HotCueColors.getOrElse(idx) { NqColors.CueInBlue }
            drawLine(
                color = cueColor,
                start = Offset(cx, 0f),
                end = Offset(cx, h),
                strokeWidth = 2f,
            )
        }
    }

    // Overview playhead cursor
    drawLine(
        color = Color.White,
        start = Offset(playX, 0f),
        end = Offset(playX, h),
        strokeWidth = 2.5f,
    )
}

private fun resolveActiveLoopRange(
    positionSec: Float,
    durationSec: Float,
    bpm: Float,
    loopBars: Int?,
): Pair<Float, Float>? {
    if (loopBars == null || loopBars <= 0 || bpm <= 20f || durationSec <= 0f) return null
    val beatPeriod = 60f / bpm
    val barDur = 4f * beatPeriod
    val loopLen = loopBars * barDur
    val loopStart = (floor((positionSec / barDur).toDouble()).toFloat() * barDur)
        .coerceIn(0f, max(0f, durationSec - barDur))
    val loopEnd = min(durationSec, loopStart + loopLen)
    return loopStart to loopEnd
}
