package com.nqdj.app.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.nqdj.app.ui.theme.NqColors
import com.nqdj.app.ui.theme.NqTextStyles
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin

/**
 * Tactile pro-DJ rotary knob rendered on Compose Canvas:
 * - Glow arc from center (bipolar -1f..+1f) or start (unipolar 0f..1.5f)
 * - Center notch tick & rotating pointer tick
 * - Vertical drag to adjust smoothly, double-tap to reset to defaultValue
 */
@Composable
fun RotaryKnob(
    label: String,
    value: Float,
    onValueChange: (Float) -> Unit,
    modifier: Modifier = Modifier,
    valueRange: ClosedFloatingPointRange<Float> = -1f..1f,
    defaultValue: Float = if (valueRange.start < 0f) 0f else 1f,
    accentColor: Color = NqColors.DeckAAmber,
    knobSize: Dp = 52.dp,
    valueFormatter: (Float) -> String = { defaultKnobReadout(it, valueRange) },
) {
    val latestValue by rememberUpdatedState(value)
    val latestOnChange by rememberUpdatedState(onValueChange)
    val latestRange by rememberUpdatedState(valueRange)
    val latestDefault by rememberUpdatedState(defaultValue)

    val span = (valueRange.endInclusive - valueRange.start).coerceAtLeast(0.001f)
    val clamped = value.coerceIn(valueRange.start, valueRange.endInclusive)
    val normalized = ((clamped - valueRange.start) / span).coerceIn(0f, 1f)
    val isCenteredDefault = abs(clamped - defaultValue) < span * 0.02f

    Column(
        modifier = modifier,
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        Text(
            text = label,
            style = NqTextStyles.HardwareLabel,
            color = NqColors.TextSecondary,
            fontSize = 9.sp,
            maxLines = 1,
        )

        Canvas(
            modifier = Modifier
                .size(knobSize)
                .pointerInput(valueRange, defaultValue) {
                    detectTapGestures(
                        onDoubleTap = {
                            latestOnChange(latestDefault.coerceIn(latestRange.start, latestRange.endInclusive))
                        },
                    )
                }
                .pointerInput(valueRange) {
                    detectVerticalDragGestures { change, dragAmount ->
                        change.consume()
                        val r = latestRange
                        val s = (r.endInclusive - r.start).coerceAtLeast(0.001f)
                        val delta = (-dragAmount / 170f) * s
                        val next = (latestValue + delta).coerceIn(r.start, r.endInclusive)
                        latestOnChange(next)
                    }
                },
        ) {
            val strokeW = size.minDimension * 0.11f
            val pad = strokeW * 1.15f
            val arcSize = Size(size.width - pad * 2f, size.height - pad * 2f)
            val topLeft = Offset(pad, pad)
            val startAngle = 135f
            val sweepTotal = 270f

            // Background track arc
            drawArc(
                color = NqColors.BorderStrong,
                startAngle = startAngle,
                sweepAngle = sweepTotal,
                useCenter = false,
                topLeft = topLeft,
                size = arcSize,
                style = Stroke(width = strokeW, cap = StrokeCap.Round),
            )

            // Center / default tick outside arc
            val defaultNorm = ((defaultValue - valueRange.start) / span).coerceIn(0f, 1f)
            val centerAngleDeg = startAngle + defaultNorm * sweepTotal
            val centerRad = centerAngleDeg * (PI / 180.0)
            val center = Offset(size.width / 2f, size.height / 2f)
            val outerTickR = size.minDimension * 0.49f
            val innerTickR = size.minDimension * 0.41f
            drawLine(
                color = if (isCenteredDefault) NqColors.TextSecondary else accentColor.copy(alpha = 0.6f),
                start = Offset(
                    center.x + (cos(centerRad) * innerTickR).toFloat(),
                    center.y + (sin(centerRad) * innerTickR).toFloat(),
                ),
                end = Offset(
                    center.x + (cos(centerRad) * outerTickR).toFloat(),
                    center.y + (sin(centerRad) * outerTickR).toFloat(),
                ),
                strokeWidth = 2f,
                cap = StrokeCap.Round,
            )

            // Active glow arc (bipolar from center if start < 0, otherwise from start)
            val isBipolar = valueRange.start < 0f
            val activeStart = if (isBipolar) 270f else startAngle
            val currentAngle = startAngle + normalized * sweepTotal
            val activeSweep = currentAngle - activeStart
            if (abs(activeSweep) > 0.5f) {
                drawArc(
                    color = accentColor.copy(alpha = 0.28f),
                    startAngle = activeStart,
                    sweepAngle = activeSweep,
                    useCenter = false,
                    topLeft = topLeft,
                    size = arcSize,
                    style = Stroke(width = strokeW * 1.75f, cap = StrokeCap.Round),
                )
                drawArc(
                    color = accentColor,
                    startAngle = activeStart,
                    sweepAngle = activeSweep,
                    useCenter = false,
                    topLeft = topLeft,
                    size = arcSize,
                    style = Stroke(width = strokeW, cap = StrokeCap.Round),
                )
            }

            // Brushed dark metallic cap
            val capRadius = size.minDimension * 0.31f
            drawCircle(
                brush = Brush.verticalGradient(
                    colors = listOf(Color(0xFF2B3544), Color(0xFF131922)),
                    startY = center.y - capRadius,
                    endY = center.y + capRadius,
                ),
                radius = capRadius,
                center = center,
            )
            drawCircle(
                color = if (isCenteredDefault) NqColors.BorderStrong else accentColor.copy(alpha = 0.65f),
                radius = capRadius,
                center = center,
                style = Stroke(width = 1.5f),
            )

            // Pointer indicator line on cap
            val pointerRad = currentAngle * (PI / 180.0)
            val pInner = capRadius * 0.25f
            val pOuter = capRadius * 0.86f
            drawLine(
                color = if (isCenteredDefault) NqColors.TextPrimary else accentColor,
                start = Offset(
                    center.x + (cos(pointerRad) * pInner).toFloat(),
                    center.y + (sin(pointerRad) * pInner).toFloat(),
                ),
                end = Offset(
                    center.x + (cos(pointerRad) * pOuter).toFloat(),
                    center.y + (sin(pointerRad) * pOuter).toFloat(),
                ),
                strokeWidth = 2.6f,
                cap = StrokeCap.Round,
            )
        }

        Text(
            text = valueFormatter(clamped),
            style = NqTextStyles.MonoReadout,
            color = if (isCenteredDefault) NqColors.TextMuted else accentColor,
            fontSize = 10.sp,
            maxLines = 1,
        )
    }
}

private fun defaultKnobReadout(value: Float, range: ClosedFloatingPointRange<Float>): String {
    if (range.start < 0f) {
        val db = (value * 12f * 10f).roundToInt() / 10f
        return when {
            abs(db) < 0.1f -> "0.0"
            db > 0f -> "+$db"
            else -> "$db"
        }
    }
    val pct = (value * 100f).roundToInt()
    return "$pct%"
}
