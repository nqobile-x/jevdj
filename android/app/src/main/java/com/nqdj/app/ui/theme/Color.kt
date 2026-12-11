package com.nqdj.app.ui.theme

import androidx.compose.ui.graphics.Color
import com.nqdj.app.model.DeckId

object NqColors {
    val ObsidianBg = Color(0xFF07090D)
    val Surface = Color(0xFF0D1117)
    val SurfaceElevated = Color(0xFF141B24)
    val SurfaceOverlay = Color(0xFF1A2330)

    val BorderSubtle = Color(0xFF212934)
    val BorderStrong = Color(0xFF2D3847)

    val DeckAAmber = Color(0xFFFFB000)
    val DeckBCyan = Color(0xFF00E5FF)
    val NeonGreen = Color(0xFF39FF88)
    val HotPink = Color(0xFFFF3B6B)
    val Purple = Color(0xFFA855F7)

    val CueInBlue = Color(0xFF38BDF8)
    val CueDropPurple = Color(0xFFA855F7)
    val CuePeakAmber = Color(0xFFF59E0B)
    val CueOutPink = Color(0xFFFB7185)

    val TextPrimary = Color(0xFFEDF2F7)
    val TextSecondary = Color(0xFF9AA8B8)
    val TextMuted = Color(0xFF6B7888)

    val VuGreen = Color(0xFF39FF88)
    val VuAmber = Color(0xFFFFB000)
    val VuRed = Color(0xFFFF3B6B)

    val HotCueColors = listOf(
        CueInBlue,
        CueDropPurple,
        CuePeakAmber,
        CueOutPink,
    )

    val HotCueLabels = listOf("IN", "DROP", "PEAK", "OUT")
}

fun deckAccentColor(deckId: DeckId): Color = when (deckId) {
    DeckId.A -> NqColors.DeckAAmber
    DeckId.B -> NqColors.DeckBCyan
}
