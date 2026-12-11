package com.nqdj.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable

private val NqDarkColorScheme = darkColorScheme(
    primary = NqColors.DeckAAmber,
    onPrimary = NqColors.ObsidianBg,
    primaryContainer = NqColors.SurfaceElevated,
    onPrimaryContainer = NqColors.DeckAAmber,
    secondary = NqColors.DeckBCyan,
    onSecondary = NqColors.ObsidianBg,
    secondaryContainer = NqColors.SurfaceElevated,
    onSecondaryContainer = NqColors.DeckBCyan,
    tertiary = NqColors.NeonGreen,
    onTertiary = NqColors.ObsidianBg,
    tertiaryContainer = NqColors.SurfaceElevated,
    onTertiaryContainer = NqColors.NeonGreen,
    error = NqColors.HotPink,
    onError = NqColors.ObsidianBg,
    background = NqColors.ObsidianBg,
    onBackground = NqColors.TextPrimary,
    surface = NqColors.Surface,
    onSurface = NqColors.TextPrimary,
    surfaceVariant = NqColors.SurfaceElevated,
    onSurfaceVariant = NqColors.TextSecondary,
    outline = NqColors.BorderStrong,
    outlineVariant = NqColors.BorderSubtle,
)

@Composable
fun NqDjTheme(
    content: @Composable () -> Unit,
) {
    MaterialTheme(
        colorScheme = NqDarkColorScheme,
        typography = NqDjTypography,
        content = content,
    )
}
