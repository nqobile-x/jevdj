package com.nqdj.app.ui.components

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.nqdj.app.model.VuLevels
import com.nqdj.app.ui.theme.NqColors
import com.nqdj.app.ui.theme.NqTextStyles
import kotlin.math.max

/**
 * Smooth animated segmented LED VU meter (green -> amber -> red peak clip indicator).
 */
@Composable
fun VuMeterBar(
    level: Float,
    modifier: Modifier = Modifier,
    vertical: Boolean = true,
    segmentCount: Int = 16,
    clip: Boolean = level >= 0.96f,
) {
    val clamped = level.coerceIn(0f, 1f)
    val animatedLevel by animateFloatAsState(
        targetValue = clamped,
        animationSpec = tween(durationMillis = 70, easing = FastOutSlowInEasing),
        label = "vuLevel",
    )

    var peakHold by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(clamped) {
        peakHold = if (clamped >= peakHold) clamped else max(clamped, peakHold * 0.90f)
    }

    Canvas(modifier = modifier) {
        val gapPx = 2.dp.toPx()
        val activeSegments = (animatedLevel * segmentCount).toInt()
        val peakSeg = ((peakHold * segmentCount).toInt() - 1).coerceIn(0, segmentCount - 1)

        if (vertical) {
            val segHeight = (size.height - gapPx * (segmentCount - 1)) / segmentCount
            for (i in 0 until segmentCount) {
                val frac = (i + 1).toFloat() / segmentCount
                val segColor = segmentColor(frac)
                val isLit = i < activeSegments || (peakHold > 0.05f && i == peakSeg)
                val isClipTop = i == segmentCount - 1 && clip
                val y = size.height - (i + 1) * segHeight - i * gapPx

                drawRoundRect(
                    color = when {
                        isClipTop -> NqColors.VuRed
                        isLit -> segColor
                        else -> segColor.copy(alpha = 0.14f)
                    },
                    topLeft = Offset(0f, y),
                    size = Size(size.width, max(1f, segHeight)),
                    cornerRadius = CornerRadius(2f, 2f),
                )
            }
        } else {
            val segWidth = (size.width - gapPx * (segmentCount - 1)) / segmentCount
            for (i in 0 until segmentCount) {
                val frac = (i + 1).toFloat() / segmentCount
                val segColor = segmentColor(frac)
                val isLit = i < activeSegments || (peakHold > 0.05f && i == peakSeg)
                val isClipTop = i == segmentCount - 1 && clip
                val x = i * (segWidth + gapPx)

                drawRoundRect(
                    color = when {
                        isClipTop -> NqColors.VuRed
                        isLit -> segColor
                        else -> segColor.copy(alpha = 0.14f)
                    },
                    topLeft = Offset(x, 0f),
                    size = Size(max(1f, segWidth), size.height),
                    cornerRadius = CornerRadius(2f, 2f),
                )
            }
        }
    }
}

/**
 * Dual-column Stereo Master VU Meter with CLIP status badge for the Mixer center strip.
 */
@Composable
fun StereoVuMeter(
    vuLevels: VuLevels,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier,
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Text(
            text = if (vuLevels.clip) "CLIP" else "MASTER",
            style = NqTextStyles.HardwareLabel,
            color = if (vuLevels.clip) NqColors.VuRed else NqColors.TextMuted,
            fontSize = 8.sp,
            maxLines = 1,
        )

        Row(
            modifier = Modifier.weight(1f, fill = true),
            horizontalArrangement = Arrangement.spacedBy(4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            VuMeterBar(
                level = vuLevels.left,
                vertical = true,
                segmentCount = 18,
                clip = vuLevels.clip,
                modifier = Modifier
                    .width(9.dp)
                    .fillMaxHeight(),
            )
            VuMeterBar(
                level = vuLevels.right,
                vertical = true,
                segmentCount = 18,
                clip = vuLevels.clip,
                modifier = Modifier
                    .width(9.dp)
                    .fillMaxHeight(),
            )
        }

        Row(
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text("L", style = NqTextStyles.HardwareLabel, color = NqColors.TextMuted, fontSize = 8.sp)
            Text("R", style = NqTextStyles.HardwareLabel, color = NqColors.TextMuted, fontSize = 8.sp)
        }
    }
}

private fun segmentColor(fraction: Float): Color = when {
    fraction >= 0.85f -> NqColors.VuRed
    fraction >= 0.65f -> NqColors.VuAmber
    else -> NqColors.VuGreen
}
