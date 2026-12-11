package com.nqdj.app.ui.library

import android.annotation.SuppressLint
import android.os.Handler
import android.os.Looper
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.nqdj.app.ai.BackgroundPlayWebView
import com.nqdj.app.ai.NqDjStandaloneAi
import com.nqdj.app.ai.YouTubeBraveEngine
import com.nqdj.app.model.DeckId
import com.nqdj.app.ui.theme.NqColors
import com.nqdj.app.ui.theme.NqTextStyles

/**
 * Embedded Brave-style Ad-Free YouTube Music browser:
 * - Blocks ad domains, midroll checks, and overlay promos
 * - Keeps playback alive in background
 * - Automatically detects the currently opened/playing track + captures its googlevideo audio URL
 * - When `autoSendToDecks` is enabled, pauses browser audio and dispatches straight to DJ decks.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun YouTubeMusicWebPlayer(
    autoSendToDecks: Boolean,
    onToggleAutoSend: (Boolean) -> Unit,
    onSendToDeck: (videoId: String, title: String, capturedStreamUrl: String?, deckId: DeckId?) -> Unit,
    onQueueTrack: (videoId: String, title: String, capturedStreamUrl: String?) -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val autoSendState by rememberUpdatedState(autoSendToDecks)
    val sendToDeckState by rememberUpdatedState(onSendToDeck)

    var detectedVideoId by remember { mutableStateOf<String?>(null) }
    var detectedTitle by remember { mutableStateOf("Tap any track in YouTube Music...") }
    var capturedAudioUrl by remember { mutableStateOf<String?>(null) }
    var lastAutoSentVideoId by remember { mutableStateOf<String?>(null) }
    val webViewRef = remember { mutableStateOf<BackgroundPlayWebView?>(null) }

    Column(
        modifier = modifier
            .clip(RoundedCornerShape(12.dp))
            .background(NqColors.Surface)
            .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(12.dp)),
    ) {
        // Brave-style top control bar: Nav + Auto-Send to Decks + Quick -> A / -> B / +Q
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .background(NqColors.SurfaceElevated)
                .padding(horizontal = 8.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(RoundedCornerShape(7.dp))
                        .background(NqColors.Surface)
                        .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(7.dp))
                        .clickable {
                            val wv = webViewRef.value
                            if (wv != null && wv.canGoBack()) wv.goBack()
                        },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                        contentDescription = "Back",
                        tint = NqColors.TextSecondary,
                        modifier = Modifier.size(16.dp),
                    )
                }

                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(RoundedCornerShape(7.dp))
                        .background(NqColors.Surface)
                        .border(1.dp, NqColors.BorderSubtle, RoundedCornerShape(7.dp))
                        .clickable { webViewRef.value?.loadUrl("https://music.youtube.com") },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Home,
                        contentDescription = "YT Music Home",
                        tint = NqColors.HotPink,
                        modifier = Modifier.size(16.dp),
                    )
                }

                Text(
                    text = detectedTitle,
                    style = NqTextStyles.PadLabel.copy(fontSize = 11.sp, fontWeight = FontWeight.SemiBold),
                    color = if (detectedVideoId != null) NqColors.TextPrimary else NqColors.TextMuted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )

                val autoBg = if (autoSendToDecks) NqColors.NeonGreen else NqColors.Surface
                val autoFg = if (autoSendToDecks) NqColors.ObsidianBg else NqColors.TextSecondary
                Row(
                    modifier = Modifier
                        .height(28.dp)
                        .clip(RoundedCornerShape(7.dp))
                        .background(autoBg)
                        .border(
                            1.dp,
                            if (autoSendToDecks) NqColors.NeonGreen else NqColors.BorderStrong,
                            RoundedCornerShape(7.dp),
                        )
                        .clickable { onToggleAutoSend(!autoSendToDecks) }
                        .padding(horizontal = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    Icon(Icons.Rounded.Bolt, contentDescription = null, tint = autoFg, modifier = Modifier.size(13.dp))
                    Text(
                        text = if (autoSendToDecks) "AUTO DECK ON" else "AUTO DECK",
                        style = NqTextStyles.HardwareLabel.copy(fontSize = 9.sp),
                        color = autoFg,
                    )
                }
            }

            if (detectedVideoId != null) {
                val vid = detectedVideoId!!
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = if (capturedAudioUrl != null) "STREAM LOCKED" else "TRACK READY",
                        style = NqTextStyles.MonoReadout.copy(fontSize = 9.sp),
                        color = if (capturedAudioUrl != null) NqColors.NeonGreen else NqColors.DeckAAmber,
                        modifier = Modifier.weight(1f),
                    )
                    BrowserDeckButton(
                        label = "SEND A",
                        accent = NqColors.DeckAAmber,
                        onClick = {
                            webViewRef.value?.evaluateJavascript(
                                "document.querySelectorAll('video,audio').forEach(function(e){e.pause();});",
                                null,
                            )
                            sendToDeckState(vid, detectedTitle, capturedAudioUrl, DeckId.A)
                        },
                    )
                    BrowserDeckButton(
                        label = "SEND B",
                        accent = NqColors.DeckBCyan,
                        onClick = {
                            webViewRef.value?.evaluateJavascript(
                                "document.querySelectorAll('video,audio').forEach(function(e){e.pause();});",
                                null,
                            )
                            sendToDeckState(vid, detectedTitle, capturedAudioUrl, DeckId.B)
                        },
                    )
                    BrowserDeckButton(
                        label = "+ Q",
                        accent = NqColors.Purple,
                        onClick = { onQueueTrack(vid, detectedTitle, capturedAudioUrl) },
                    )
                }
            }
        }

        val mainHandler = remember { Handler(Looper.getMainLooper()) }

        AndroidView(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
            factory = { ctx ->
                val cm = CookieManager.getInstance()
                cm.setAcceptCookie(true)
                BackgroundPlayWebView(ctx).apply {
                    layoutParams = ViewGroup.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT,
                    )
                    keepAliveInBackground = !autoSendState
                    cm.setAcceptThirdPartyCookies(this, true)
                    settings.apply {
                        javaScriptEnabled = true
                        domStorageEnabled = true
                        mediaPlaybackRequiresUserGesture = false
                        mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
                        userAgentString = YouTubeBraveEngine.MOBILE_CHROME_UA
                    }
                    webChromeClient = WebChromeClient()

                    val bridge = object {
                        @JavascriptInterface
                        fun onTrackState(url: String, title: String, isPlaying: Boolean) {
                            val cleanTitle = YouTubeBraveEngine.cleanWebPageTitle(title)
                            val vid = NqDjStandaloneAi.extractYouTubeVideoId(url)
                            mainHandler.post {
                                if (vid != null) {
                                    val changed = detectedVideoId != vid
                                    detectedVideoId = vid
                                    if (cleanTitle.isNotBlank()) detectedTitle = cleanTitle
                                    if (changed) {
                                        // Clear stale URL from previous track
                                        if (capturedAudioUrl?.contains(vid) != true) {
                                            capturedAudioUrl = null
                                        }
                                    }
                                    if (autoSendState && isPlaying && lastAutoSentVideoId != vid) {
                                        lastAutoSentVideoId = vid
                                        evaluateJavascript(
                                            "document.querySelectorAll('video,audio').forEach(function(e){e.pause();e.muted=true;});",
                                            null,
                                        )
                                        sendToDeckState(vid, cleanTitle, capturedAudioUrl, null)
                                    }
                                }
                            }
                        }
                    }
                    addJavascriptInterface(bridge, "NqDjWebBridge")

                    val trackerTask = object : Runnable {
                        override fun run() {
                            if (webViewRef.value == null) return
                            keepAliveInBackground = !autoSendState
                            evaluateJavascript(
                                """
                                (function() {
                                  ${YouTubeBraveEngine.AD_SKIP_MUTE_JS}
                                  var titleEl = document.querySelector('ytmusic-player-bar .title, ytm-slim-video-metadata-section-renderer .slim-video-information-title');
                                  var byEl = document.querySelector('ytmusic-player-bar .byline');
                                  var rawTitle = titleEl ? (titleEl.innerText || '') : document.title;
                                  var artist = byEl ? (byEl.innerText || '').split('•')[0].trim() : '';
                                  var fullTitle = (artist && rawTitle && rawTitle.indexOf(artist) === -1) ? (rawTitle + ' - ' + artist) : rawTitle;
                                  var v = document.querySelector('video, audio');
                                  var playing = !!(v && !v.paused && v.readyState >= 2);
                                  NqDjWebBridge.onTrackState(window.location.href || '', fullTitle || '', playing);
                                })();
                                """.trimIndent(),
                                null,
                            )
                            mainHandler.postDelayed(this, 750L)
                        }
                    }

                    webViewClient = object : WebViewClient() {
                        override fun onPageFinished(view: WebView?, url: String?) {
                            mainHandler.removeCallbacks(trackerTask)
                            mainHandler.post(trackerTask)
                        }

                        override fun shouldInterceptRequest(
                            view: WebView?,
                            request: WebResourceRequest?,
                        ): WebResourceResponse? {
                            val reqUrl = request?.url?.toString() ?: return null
                            if (YouTubeBraveEngine.isAdOrTrackerUrl(reqUrl)) {
                                return YouTubeBraveEngine.emptyBlockedResponse()
                            }
                            if (reqUrl.contains("googlevideo.com/videoplayback")) {
                                val lower = reqUrl.lowercase()
                                if (lower.contains("mime=audio") || lower.contains("mime%3daudio")) {
                                    mainHandler.post {
                                        capturedAudioUrl = reqUrl
                                    }
                                }
                            }
                            return null
                        }
                    }

                    webViewRef.value = this
                    loadUrl("https://music.youtube.com")
                    mainHandler.postDelayed(trackerTask, 1200L)
                }
            },
            update = { wv ->
                wv.keepAliveInBackground = !autoSendState
            },
        )

        DisposableEffect(context) {
            onDispose {
                mainHandler.removeCallbacksAndMessages(null)
                webViewRef.value?.let { wv ->
                    runCatching {
                        wv.stopLoading()
                        wv.loadUrl("about:blank")
                        wv.removeJavascriptInterface("NqDjWebBridge")
                        wv.destroy()
                    }
                }
                webViewRef.value = null
            }
        }
    }
}

@Composable
private fun BrowserDeckButton(
    label: String,
    accent: androidx.compose.ui.graphics.Color,
    onClick: () -> Unit,
) {
    Box(
        modifier = Modifier
            .height(26.dp)
            .clip(RoundedCornerShape(6.dp))
            .background(accent.copy(alpha = 0.18f))
            .border(1.dp, accent.copy(alpha = 0.65f), RoundedCornerShape(6.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 9.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            style = NqTextStyles.PadLabel.copy(fontSize = 10.sp),
            color = accent,
        )
    }
}
