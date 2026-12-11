package com.nqdj.app.ui.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.nqdj.app.model.AvatarMood
import com.nqdj.app.model.AvatarState
import com.nqdj.app.model.VuLevels
import com.nqdj.app.ui.theme.NqColors
import com.nqdj.app.ui.theme.NqTextStyles
import java.util.Locale
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin

private val AvatarHeadFill = Color(0xFF161B22)
private val AvatarHeadStroke = Color(0xFF39414C)
private val AvatarHeadband = Color(0xFF2A3038)
private val AvatarVisorBg = Color(0xFF07090C)
private val AvatarMouthColor = Color(0xFFE8EDF2)
private val AvatarOnAirRed = Color(0xFFFF3B4D)
private val AvatarOnAirBg = Color(0xFFB3142A)
private val AvatarSleepAntenna = Color(0xFF3A424D)
private val AvatarCrestGray = Color(0xFF7F8C9B)

/**
 * Compact header card showing the animated NQ DJ Avatar Robot (56.dp), live speech/status
 * bubble, Master BPM, and quick AUTO toggle for the Decks tab.
 */
@Composable
fun NqAvatarMiniBooth(
    avatar: AvatarState,
    masterBpm: Float,
    crossfader: Float,
    vuLevels: VuLevels,
    autoDjEnabled: Boolean,
    onToggleAutoDj: () -> Unit,
    onAvatarTap: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val activeAccent = when {
        avatar.onAir || avatar.mood == AvatarMood.LISTENING -> AvatarOnAirRed
        autoDjEnabled -> NqColors.NeonGreen
        avatar.mood == AvatarMood.MIXING -> NqColors.DeckBCyan
        else -> NqColors.DeckAAmber
    }
    val borderColor by animateColorAsState(
        targetValue = if (autoDjEnabled || avatar.mood == AvatarMood.TALKING || avatar.onAir) {
            activeAccent.copy(alpha = 0.65f)
        } else {
            NqColors.BorderSubtle
        },
        label = "miniBoothBorder",
    )

    Row(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(
                Brush.horizontalGradient(
                    colors = listOf(Color(0xFF141B26), NqColors.Surface),
                ),
            )
            .border(1.dp, borderColor, RoundedCornerShape(12.dp))
            .clickable(onClick = onAvatarTap)
            .padding(horizontal = 10.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        NqAvatarRobotCanvas(
            avatar = avatar,
            masterBpm = masterBpm,
            crossfader = crossfader,
            vuLevels = vuLevels,
            robotSize = 56.dp,
            showHands = true,
        )

        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(
                    text = "NQ DJ",
                    style = NqTextStyles.PadLabel,
                    color = NqColors.TextPrimary,
                    fontSize = 11.sp,
                )
                if (avatar.onAir) {
                    OnAirBadge()
                }
                Text(
                    text = if (masterBpm > 0f) String.format(Locale.US, "%.1f BPM", masterBpm) else "--.- BPM",
                    style = NqTextStyles.MonoReadout,
                    color = NqColors.DeckBCyan,
                    fontSize = 10.sp,
                )
            }

            AvatarSpeechStrip(
                avatar = avatar,
                autoDjEnabled = autoDjEnabled,
                compact = true,
            )
        }

        // Quick AUTO pill toggle
        val pillBg by animateColorAsState(
            targetValue = if (autoDjEnabled) NqColors.NeonGreen.copy(alpha = 0.22f) else NqColors.SurfaceOverlay,
            label = "autoPillBg",
        )
        Box(
            modifier = Modifier
                .clip(RoundedCornerShape(20.dp))
                .background(pillBg)
                .border(
                    width = 1.dp,
                    color = if (autoDjEnabled) NqColors.NeonGreen else NqColors.BorderStrong,
                    shape = RoundedCornerShape(20.dp),
                )
                .clickable(onClick = onToggleAutoDj)
                .padding(horizontal = 11.dp, vertical = 6.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = "AUTO",
                style = NqTextStyles.PadLabel,
                color = if (autoDjEnabled) NqColors.NeonGreen else NqColors.TextSecondary,
                fontSize = 10.sp,
            )
        }
    }
}

/**
 * Full hero booth card for the Auto DJ tab with large animated NQ DJ Avatar Robot (104.dp),
 * booth desk with spinning jogs & DJ hands, speech bubble, AUTO DJ toggle, MIX NOW button,
 * and built-in Ask NQ DJ command input.
 */
@Composable
fun NqAvatarFullBooth(
    avatar: AvatarState,
    masterBpm: Float,
    crossfader: Float,
    vuLevels: VuLevels,
    autoDjEnabled: Boolean,
    onToggleAutoDj: () -> Unit,
    onAskDj: (String) -> Unit,
    onMixNow: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var promptText by rememberSaveable { mutableStateOf("") }
    val sendPrompt = {
        val trimmed = promptText.trim()
        if (trimmed.isNotEmpty()) {
            onAskDj(trimmed)
            promptText = ""
        }
    }

    val isActive = autoDjEnabled || avatar.mood == AvatarMood.MIXING || avatar.mood == AvatarMood.TALKING
    val activeAccent = when {
        avatar.onAir || avatar.mood == AvatarMood.LISTENING -> AvatarOnAirRed
        avatar.mood == AvatarMood.MIXING -> NqColors.DeckBCyan
        autoDjEnabled -> NqColors.NeonGreen
        else -> NqColors.DeckAAmber
    }

    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(
                Brush.verticalGradient(
                    colors = listOf(Color(0xFF1A2230), Color(0xFF0B0E13)),
                ),
            )
            .border(
                width = 1.2.dp,
                color = if (isActive) activeAccent.copy(alpha = 0.58f) else NqColors.BorderSubtle,
                shape = RoundedCornerShape(14.dp),
            )
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        // Top status header: ON AIR badge + BPM + AUTO DJ Switch + MIX NOW
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = "NQ BOOTH",
                    style = NqTextStyles.PadLabel.copy(fontSize = 13.sp),
                    color = NqColors.TextPrimary,
                )
                if (avatar.onAir) {
                    OnAirBadge()
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(5.dp))
                        .background(NqColors.SurfaceOverlay)
                        .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(5.dp))
                        .padding(horizontal = 6.dp, vertical = 2.dp),
                ) {
                    Text(
                        text = if (masterBpm > 0f) String.format(Locale.US, "%.1f BPM", masterBpm) else "--.- BPM",
                        style = NqTextStyles.MonoReadout,
                        color = NqColors.DeckBCyan,
                        fontSize = 10.sp,
                    )
                }
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text(
                        text = "AUTO DJ",
                        style = NqTextStyles.HardwareLabel,
                        color = if (autoDjEnabled) NqColors.NeonGreen else NqColors.TextSecondary,
                        fontSize = 9.sp,
                    )
                    Switch(
                        checked = autoDjEnabled,
                        onCheckedChange = { onToggleAutoDj() },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = NqColors.ObsidianBg,
                            checkedTrackColor = NqColors.NeonGreen,
                            uncheckedThumbColor = NqColors.TextSecondary,
                            uncheckedTrackColor = NqColors.SurfaceOverlay,
                        ),
                    )
                }

                Button(
                    onClick = onMixNow,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = NqColors.DeckAAmber,
                        contentColor = NqColors.ObsidianBg,
                    ),
                    shape = RoundedCornerShape(10.dp),
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 7.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.PlayArrow,
                        contentDescription = null,
                        modifier = Modifier.size(15.dp),
                    )
                    Spacer(modifier = Modifier.width(3.dp))
                    Text(
                        text = "MIX NOW",
                        style = NqTextStyles.PadLabel,
                        fontSize = 10.sp,
                    )
                }
            }
        }

        // Speech Bubble above the robot
        AvatarSpeechStrip(
            avatar = avatar,
            autoDjEnabled = autoDjEnabled,
            compact = false,
        )

        // Hero Avatar Robot + DJ Hands + Booth Desk
        Column(
            modifier = Modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            NqAvatarRobotCanvas(
                avatar = avatar,
                masterBpm = masterBpm,
                crossfader = crossfader,
                vuLevels = vuLevels,
                robotSize = 104.dp,
                showHands = false,
            )

            BoothHandsAndDesk(
                avatar = avatar,
                masterBpm = masterBpm,
                crossfader = crossfader,
            )
        }

        // Built-in "Ask NQ DJ..." command bar
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(10.dp))
                .background(NqColors.ObsidianBg)
                .border(1.dp, NqColors.BorderStrong, RoundedCornerShape(10.dp))
                .padding(start = 12.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Box(modifier = Modifier.weight(1f)) {
                if (promptText.isEmpty()) {
                    Text(
                        text = "Ask NQ DJ (e.g. play amapiano, switch it up)...",
                        style = NqTextStyles.MonoReadout,
                        color = NqColors.TextMuted,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                BasicTextField(
                    value = promptText,
                    onValueChange = { promptText = it },
                    singleLine = true,
                    textStyle = TextStyle(
                        color = NqColors.TextPrimary,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Medium,
                    ),
                    cursorBrush = SolidColor(NqColors.DeckBCyan),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { sendPrompt() }),
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            IconButton(
                onClick = sendPrompt,
                enabled = promptText.isNotBlank(),
                modifier = Modifier
                    .size(34.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(
                        if (promptText.isNotBlank()) NqColors.DeckBCyan.copy(alpha = 0.22f)
                        else Color.Transparent,
                    ),
            ) {
                Icon(
                    imageVector = Icons.AutoMirrored.Rounded.Send,
                    contentDescription = "Send command to NQ DJ",
                    tint = if (promptText.isNotBlank()) NqColors.DeckBCyan else NqColors.TextMuted,
                    modifier = Modifier.size(18.dp),
                )
            }
        }
    }
}

@Composable
private fun OnAirBadge() {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(4.dp))
            .background(AvatarOnAirBg)
            .border(1.dp, AvatarOnAirRed, RoundedCornerShape(4.dp))
            .padding(horizontal = 6.dp, vertical = 2.dp),
    ) {
        Text(
            text = "ON AIR · NQ FM",
            style = NqTextStyles.HardwareLabel.copy(fontSize = 8.sp),
            color = Color.White,
        )
    }
}

@Composable
private fun AvatarSpeechStrip(
    avatar: AvatarState,
    autoDjEnabled: Boolean,
    compact: Boolean,
) {
    var dotPhase by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(avatar.mood) {
        if (avatar.mood != AvatarMood.THINKING) return@LaunchedEffect
        var lastNs = 0L
        while (true) {
            withFrameNanos { now ->
                if (lastNs != 0L) {
                    val dt = (now - lastNs) / 1_000_000_000f
                    dotPhase = (dotPhase + dt) % 0.9f
                }
                lastNs = now
            }
        }
    }

    val bubbleText = avatar.line?.takeIf { it.isNotBlank() }
        ?: avatar.commandReply?.takeIf { it.isNotBlank() && avatar.mood == AvatarMood.TALKING }

    when {
        avatar.mood == AvatarMood.THINKING -> {
            Row(
                modifier = Modifier
                    .clip(RoundedCornerShape(8.dp))
                    .background(AvatarMouthColor)
                    .padding(horizontal = 10.dp, vertical = if (compact) 4.dp else 6.dp),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                repeat(3) { index ->
                    val phaseOffset = (dotPhase - index * 0.2f + 0.9f) % 0.9f
                    val alpha = if (phaseOffset < 0.45f) 1f else 0.3f
                    Box(
                        modifier = Modifier
                            .size(6.dp)
                            .alpha(alpha)
                            .clip(CircleShape)
                            .background(NqColors.ObsidianBg),
                    )
                }
            }
        }

        avatar.mood == AvatarMood.LISTENING -> {
            val listenLine = bubbleText ?: "I'm listening, ${avatar.listenerName.ifBlank { "NQ" }}..."
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(8.dp))
                    .background(AvatarOnAirRed)
                    .padding(horizontal = 10.dp, vertical = if (compact) 4.dp else 6.dp),
            ) {
                Text(
                    text = listenLine,
                    style = NqTextStyles.PadLabel.copy(fontSize = if (compact) 11.sp else 12.sp),
                    color = Color.White,
                    maxLines = if (compact) 1 else 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }

        bubbleText != null -> {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(8.dp))
                    .background(AvatarMouthColor)
                    .padding(horizontal = 10.dp, vertical = if (compact) 4.dp else 6.dp),
            ) {
                Text(
                    text = bubbleText,
                    style = NqTextStyles.PadLabel.copy(
                        fontSize = if (compact) 11.sp else 12.sp,
                        fontWeight = FontWeight.SemiBold,
                    ),
                    color = NqColors.ObsidianBg,
                    maxLines = if (compact) 1 else 3,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }

        else -> {
            val fallback = when (avatar.mood) {
                AvatarMood.SLEEP -> "Booth asleep · Tap to connect or load a track"
                AvatarMood.MIXING -> if (autoDjEnabled) "Auto DJ mixing live on the decks" else "On the decks · Vibing live"
                AvatarMood.TALKING -> "Speaking to the booth..."
                AvatarMood.IDLE -> if (autoDjEnabled) "Auto DJ armed · Ready to mix" else "In the booth · Ready"
                AvatarMood.THINKING, AvatarMood.LISTENING -> ""
            }
            Text(
                text = fallback,
                style = NqTextStyles.MonoReadout.copy(fontSize = if (compact) 10.sp else 11.sp),
                color = NqColors.TextSecondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun NqAvatarRobotCanvas(
    avatar: AvatarState,
    masterBpm: Float,
    crossfader: Float,
    vuLevels: VuLevels,
    robotSize: Dp,
    showHands: Boolean,
    modifier: Modifier = Modifier,
) {
    val textMeasurer = rememberTextMeasurer()
    val safeBpm = masterBpm.coerceIn(60f, 200f)

    var elapsedSec by remember { mutableFloatStateOf(0f) }
    var beatPhase by remember { mutableFloatStateOf(0f) }
    var kickLevel by remember { mutableFloatStateOf(0f) }
    var talkEnv by remember { mutableFloatStateOf(0f) }
    val smoothBars = remember { FloatArray(7) { 0.12f } }

    LaunchedEffect(safeBpm, avatar.mood, vuLevels.peak, vuLevels.deckA, vuLevels.deckB) {
        var lastNs = 0L
        while (true) {
            withFrameNanos { now ->
                if (lastNs != 0L) {
                    val dt = ((now - lastNs) / 1_000_000_000f).coerceIn(0f, 0.05f)
                    elapsedSec += dt
                    val beatsPerSec = safeBpm / 60f
                    beatPhase = (beatPhase + dt * beatsPerSec * (2f * PI.toFloat())) % (2f * PI.toFloat())

                    // Kick-drum envelope reacts to vuLevels.peak & BPM pulse
                    val beatKick = ((sin(beatPhase - PI.toFloat() / 2f) + 1f) * 0.5f)
                    val targetKick = (vuLevels.peak * 0.85f + beatKick * vuLevels.peak * 0.5f).coerceIn(0f, 1f)
                    kickLevel = if (targetKick > kickLevel) targetKick else kickLevel * 0.90f + targetKick * 0.10f

                    // Talk envelope
                    val talkPulse = 0.5f + 0.35f * sin(elapsedSec * 22f) + 0.15f * cos(elapsedSec * 37f)
                    val targetTalk = if (avatar.mood == AvatarMood.TALKING) {
                        max(talkPulse, vuLevels.peak).coerceIn(0f, 1f)
                    } else {
                        0f
                    }
                    talkEnv = talkEnv * 0.55f + targetTalk * 0.45f

                    // 7-band equalizer bars driven by vuLevels + BPM harmonics
                    val deckBlend = (vuLevels.deckA * (1f - crossfader) + vuLevels.deckB * crossfader)
                        .coerceAtLeast(vuLevels.peak)
                    for (b in 0 until 7) {
                        val bandPulse = 0.55f + 0.45f * sin(beatPhase * (1f + b * 0.35f) + b * 0.85f)
                        val channelBias = if (b < 3) vuLevels.left else if (b > 4) vuLevels.right else deckBlend
                        val energy = max(vuLevels.peak, channelBias)
                        val raw = (energy * (0.65f + 0.55f * bandPulse) * (0.95f - b * 0.04f)).coerceIn(0.05f, 1f)
                        smoothBars[b] = if (raw > smoothBars[b]) raw else smoothBars[b] * 0.86f + raw * 0.14f
                    }
                }
                lastNs = now
            }
        }
    }

    val isSleep = avatar.mood == AvatarMood.SLEEP
    val showSpectrum = (avatar.mood == AvatarMood.MIXING || avatar.mood == AvatarMood.IDLE) && vuLevels.peak > 0.03f
    val isAlertAntenna = avatar.mood == AvatarMood.LISTENING || avatar.onAir

    // Natural periodic blink every 3.4s for 160ms
    val blinkCycle = elapsedSec % 3.4f
    val eyeScaleY = when {
        isSleep -> 0.2f
        blinkCycle in 3.18f..3.34f -> {
            val mid = (blinkCycle - 3.18f) / 0.16f
            val close = 1f - sin(mid * PI.toFloat())
            close.coerceIn(0.12f, 1f)
        }
        else -> 1f
    }

    val bobY = when (avatar.mood) {
        AvatarMood.IDLE, AvatarMood.MIXING, AvatarMood.TALKING -> ((sin(beatPhase) + 1f) * 0.5f) * 4.5f
        else -> 0f
    }
    val headTiltDeg = when (avatar.mood) {
        AvatarMood.THINKING -> sin(elapsedSec * 3.9f) * 6f
        AvatarMood.IDLE, AvatarMood.MIXING, AvatarMood.TALKING -> {
            val xfAngle = (crossfader - 0.5f) * 24f * 0.2f
            ((sin(beatPhase) + 1f) * 0.5f) * xfAngle
        }
        else -> 0f
    }

    Canvas(
        modifier = modifier
            .size(robotSize)
            .alpha(if (isSleep) 0.55f else 1f),
    ) {
        val s = min(size.width, size.height) / 120f
        val xfOffset = (crossfader - 0.5f) * 8f * s

        // 1. Pulsing neon kick-drum halo behind head
        if (!isSleep) {
            val haloRadius = (36f + kickLevel * 9f) * s
            val haloAlpha = (0.08f + kickLevel * 0.50f).coerceIn(0.08f, 0.65f)
            val haloCenter = Offset(60f * s, 58f * s)
            drawCircle(
                brush = Brush.radialGradient(
                    colorStops = arrayOf(
                        0.55f to NqColors.DeckBCyan.copy(alpha = 0f),
                        0.80f to NqColors.DeckBCyan.copy(alpha = 0.90f * haloAlpha),
                        1.00f to NqColors.DeckAAmber.copy(alpha = 0f),
                    ),
                    center = haloCenter,
                    radius = haloRadius,
                ),
                radius = haloRadius,
                center = haloCenter,
            )
        }

        // Animated head assembly (bob + tilt)
        withTransform({
            translate(top = bobY * s)
            rotate(degrees = headTiltDeg, pivot = Offset(60f * s, 108f * s))
        }) {
            // 2. Dark steel curved headband
            val headbandPath = Path().apply {
                moveTo(22f * s, 58f * s)
                cubicTo(22f * s, 18f * s, 98f * s, 18f * s, 98f * s, 58f * s)
            }
            drawPath(
                path = headbandPath,
                color = AvatarHeadband,
                style = Stroke(width = 7f * s, cap = StrokeCap.Round),
            )

            // 3. Matte obsidian head (#161B22) with steel border (#39414C)
            drawRoundRect(
                color = AvatarHeadFill,
                topLeft = Offset(30f * s, 30f * s),
                size = Size(60f * s, 56f * s),
                cornerRadius = CornerRadius(18f * s, 18f * s),
            )
            drawRoundRect(
                color = AvatarHeadStroke,
                topLeft = Offset(30f * s, 30f * s),
                size = Size(60f * s, 56f * s),
                cornerRadius = CornerRadius(18f * s, 18f * s),
                style = Stroke(width = 2f * s),
            )

            // 4. "NQ" crest plate
            val crestLayout = textMeasurer.measure(
                text = "NQ",
                style = TextStyle(
                    color = AvatarCrestGray,
                    fontSize = (7.5f * s).toSp(),
                    fontWeight = FontWeight.Bold,
                    letterSpacing = (1.6f * s).toSp(),
                ),
            )
            drawText(
                textLayoutResult = crestLayout,
                topLeft = Offset(
                    60f * s - crestLayout.size.width / 2f,
                    38f * s - crestLayout.size.height / 2f,
                ),
            )

            // 5. Gradient cyber visor (#FFB000 -> #00E5FF)
            val visorBrush = Brush.linearGradient(
                colors = listOf(NqColors.DeckAAmber, NqColors.DeckBCyan),
                start = Offset(37f * s, 56f * s),
                end = Offset(83f * s, 56f * s),
            )
            drawRoundRect(
                color = AvatarVisorBg,
                topLeft = Offset(37f * s, 46f * s),
                size = Size(46f * s, 20f * s),
                cornerRadius = CornerRadius(10f * s, 10f * s),
            )
            drawRoundRect(
                brush = visorBrush,
                topLeft = Offset(37f * s, 46f * s),
                size = Size(46f * s, 20f * s),
                cornerRadius = CornerRadius(10f * s, 10f * s),
                style = Stroke(width = 2f * s),
            )

            // Inner visor content clipped cleanly
            val visorClip = Path().apply {
                addRoundRect(
                    androidx.compose.ui.geometry.RoundRect(
                        left = 39f * s,
                        top = 48f * s,
                        right = 81f * s,
                        bottom = 64f * s,
                        cornerRadius = CornerRadius(7f * s, 7f * s),
                    ),
                )
            }
            clipPath(visorClip) {
                if (showSpectrum) {
                    // 7 vertical spectrum analyzer equalizer bars
                    val barSlotW = 42f / 7f
                    val barW = (barSlotW - 2f) * s
                    for (i in 0 until 7) {
                        val h = (1.5f + smoothBars[i] * 13f) * s
                        val barColor = when {
                            i < 3 -> NqColors.DeckAAmber
                            i < 5 -> NqColors.NeonGreen
                            else -> NqColors.DeckBCyan
                        }
                        val x = (39f + i * barSlotW + 1f) * s
                        val y = 56f * s - h / 2f
                        drawRoundRect(
                            color = barColor,
                            topLeft = Offset(x, y),
                            size = Size(barW, h),
                            cornerRadius = CornerRadius(1f * s, 1f * s),
                        )
                    }
                } else {
                    // Expressive glowing Amber (left) & Cyan (right) circular eyes
                    val eyeLookX = if (avatar.mood == AvatarMood.THINKING) sin(elapsedSec * 3.9f) * 2f * s else 0f
                    val eyeRadius = (if (avatar.mood == AvatarMood.LISTENING) 5f else 4f) * s

                    withTransform({
                        scale(scaleX = 1f, scaleY = eyeScaleY, pivot = Offset(50f * s + eyeLookX, 56f * s))
                    }) {
                        drawCircle(
                            color = NqColors.DeckAAmber.copy(alpha = 0.28f),
                            radius = eyeRadius * 1.45f,
                            center = Offset(50f * s + eyeLookX, 56f * s),
                        )
                        drawCircle(
                            color = NqColors.DeckAAmber,
                            radius = eyeRadius,
                            center = Offset(50f * s + eyeLookX, 56f * s),
                        )
                    }

                    withTransform({
                        scale(scaleX = 1f, scaleY = eyeScaleY, pivot = Offset(70f * s + eyeLookX, 56f * s))
                    }) {
                        drawCircle(
                            color = NqColors.DeckBCyan.copy(alpha = 0.28f),
                            radius = eyeRadius * 1.45f,
                            center = Offset(70f * s + eyeLookX, 56f * s),
                        )
                        drawCircle(
                            color = NqColors.DeckBCyan,
                            radius = eyeRadius,
                            center = Offset(70f * s + eyeLookX, 56f * s),
                        )
                    }
                }
            }

            // 6. Animated glowing mouth bar (#E8EDF2)
            val mouthH = (if (avatar.mood == AvatarMood.TALKING) 2f + talkEnv * 9f else 3f) * s
            drawRoundRect(
                color = AvatarMouthColor,
                topLeft = Offset(52f * s, 74.5f * s - mouthH / 2f),
                size = Size(16f * s, mouthH),
                cornerRadius = CornerRadius(1.5f * s, 1.5f * s),
            )

            // 7. Ear cups: Amber left, Cyan right
            drawRoundRect(
                color = NqColors.DeckAAmber,
                topLeft = Offset(14f * s, 48f * s),
                size = Size(14f * s, 24f * s),
                cornerRadius = CornerRadius(6f * s, 6f * s),
            )
            drawRoundRect(
                color = NqColors.DeckBCyan,
                topLeft = Offset(92f * s, 48f * s),
                size = Size(14f * s, 24f * s),
                cornerRadius = CornerRadius(6f * s, 6f * s),
            )

            // 8. Top antenna + optional expanding sonar ring
            drawLine(
                color = AvatarHeadStroke,
                start = Offset(60f * s, 30f * s),
                end = Offset(60f * s, 20f * s),
                strokeWidth = 2f * s,
            )
            val antennaColor = when {
                isSleep -> AvatarSleepAntenna
                isAlertAntenna -> AvatarOnAirRed
                else -> NqColors.NeonGreen
            }
            val antennaPulse = if (isSleep) 1f else 0.55f + 0.45f * ((sin(beatPhase) + 1f) * 0.5f)
            drawCircle(
                color = antennaColor.copy(alpha = antennaPulse),
                radius = 3.5f * s,
                center = Offset(60f * s, 17f * s),
            )
            if (isAlertAntenna && !isSleep) {
                val ringT = elapsedSec % 1.0f
                val ringR = (5f + ringT * 9f) * s
                drawCircle(
                    color = AvatarOnAirRed.copy(alpha = (1f - ringT).coerceIn(0f, 1f)),
                    radius = ringR,
                    center = Offset(60f * s, 17f * s),
                    style = Stroke(width = 1.5f * s),
                )
            }
        }

        // Compact subtle DJ hands near bottom in Mini Booth
        if (showHands && !isSleep) {
            val scratch = if (avatar.mood == AvatarMood.MIXING) sin(beatPhase * 0.5f) * 3f * s else 0f
            drawRoundRect(
                color = NqColors.DeckAAmber,
                topLeft = Offset(22f * s + xfOffset + scratch, 104f * s),
                size = Size(16f * s, 7f * s),
                cornerRadius = CornerRadius(3.5f * s, 3.5f * s),
            )
            drawRoundRect(
                color = NqColors.DeckBCyan,
                topLeft = Offset(82f * s + xfOffset - scratch, 104f * s),
                size = Size(16f * s, 7f * s),
                cornerRadius = CornerRadius(3.5f * s, 3.5f * s),
            )
        }
    }
}

@Composable
private fun BoothHandsAndDesk(
    avatar: AvatarState,
    masterBpm: Float,
    crossfader: Float,
) {
    val safeBpm = masterBpm.coerceIn(60f, 200f)
    var spinDeg by remember { mutableFloatStateOf(0f) }
    var scratchPhase by remember { mutableFloatStateOf(0f) }

    val spinning = avatar.mood == AvatarMood.IDLE || avatar.mood == AvatarMood.MIXING || avatar.mood == AvatarMood.TALKING
    LaunchedEffect(safeBpm, avatar.mood) {
        if (!spinning) return@LaunchedEffect
        var lastNs = 0L
        while (true) {
            withFrameNanos { now ->
                if (lastNs != 0L) {
                    val dt = ((now - lastNs) / 1_000_000_000f).coerceIn(0f, 0.05f)
                    val beatsPerSec = safeBpm / 60f
                    spinDeg = (spinDeg + dt * (beatsPerSec / 4f) * 360f) % 360f
                    scratchPhase = (scratchPhase + dt * beatsPerSec * PI.toFloat()) % (2f * PI.toFloat())
                }
                lastNs = now
            }
        }
    }

    val xfShiftPx = (crossfader - 0.5f) * 20f
    val scratchShift = if (avatar.mood == AvatarMood.MIXING) sin(scratchPhase) * 8f else 0f

    Column(
        modifier = Modifier.fillMaxWidth(),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // Subtle moving left/right DJ hands reacting to crossfader
        Box(
            modifier = Modifier
                .width(156.dp)
                .height(14.dp),
        ) {
            Box(
                modifier = Modifier
                    .align(Alignment.CenterStart)
                    .padding(start = 18.dp)
                    .offset { IntOffset((xfShiftPx + scratchShift).roundToInt(), 0) }
                    .size(width = 22.dp, height = 10.dp)
                    .clip(RoundedCornerShape(5.dp))
                    .background(NqColors.DeckAAmber),
            )
            Box(
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .padding(end = 18.dp)
                    .offset { IntOffset((xfShiftPx - scratchShift).roundToInt(), 0) }
                    .size(width = 22.dp, height = 10.dp)
                    .clip(RoundedCornerShape(5.dp))
                    .background(NqColors.DeckBCyan),
            )
        }

        // Booth desk with twin spinning jogs and "NQ DJ" nameplate
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(32.dp)
                .clip(RoundedCornerShape(6.dp))
                .background(
                    Brush.verticalGradient(
                        colors = listOf(Color(0xFF161D27), Color(0xFF0E131A)),
                    ),
                )
                .border(1.dp, NqColors.BorderStrong, RoundedCornerShape(6.dp))
                .padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            MiniBoothJog(color = NqColors.DeckAAmber, angleDeg = spinDeg)
            Text(
                text = "N Q   D J",
                style = NqTextStyles.HardwareLabel.copy(fontSize = 10.sp, letterSpacing = 2.4.sp),
                color = NqColors.TextSecondary,
            )
            MiniBoothJog(color = NqColors.DeckBCyan, angleDeg = -spinDeg)
        }
    }
}

@Composable
private fun MiniBoothJog(
    color: Color,
    angleDeg: Float,
) {
    Canvas(modifier = Modifier.size(20.dp)) {
        val r = size.minDimension / 2f
        val center = Offset(size.width / 2f, size.height / 2f)
        drawCircle(
            color = color.copy(alpha = 0.14f),
            radius = r,
            center = center,
        )
        drawCircle(
            color = color,
            radius = r - 1.5.dp.toPx(),
            center = center,
            style = Stroke(width = 1.8.dp.toPx()),
        )
        val rad = (angleDeg - 90f) * (PI.toFloat() / 180f)
        drawLine(
            color = color,
            start = center,
            end = Offset(
                center.x + cos(rad) * (r * 0.72f),
                center.y + sin(rad) * (r * 0.72f),
            ),
            strokeWidth = 2.dp.toPx(),
            cap = StrokeCap.Round,
        )
    }
}
