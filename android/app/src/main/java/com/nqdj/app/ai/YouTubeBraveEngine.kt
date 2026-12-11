package com.nqdj.app.ai

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.os.Handler
import android.os.Looper
import android.view.View
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.io.BufferedInputStream
import java.io.ByteArrayInputStream
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL

/**
 * Brave-style on-device YouTube Music Chromium WebView engine:
 * - Network + DOM ad-blocker (blocks ad hosts, telemetry, midroll probes, and ad videoplayback params)
 * - Background playback WebView override (keeps audio alive across tabs/lock)
 * - Headless dual-pass stream resolver that captures & validates direct playable audio containers
 *   (M4A / MP4 / WebM / Ogg) directly on-device with zero PC backend required.
 */
object YouTubeBraveEngine {

    private val resolveMutex = Mutex()
    private val inMemoryCache = java.util.concurrent.ConcurrentHashMap<String, String>()

    const val MOBILE_CHROME_UA =
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.6613.88 Mobile Safari/537.36"

    private val AD_HOST_KEYWORDS = listOf(
        "doubleclick.net",
        "googlesyndication.com",
        "googleadservices.com",
        "adservice.google.",
        "imasdk.googleapis.com",
        "pubads.g.doubleclick.net",
        "securepubads.g.doubleclick.net",
        "google-analytics.com",
        "googletagmanager.com",
    )

    private val AD_PATH_KEYWORDS = listOf(
        "/pagead/",
        "/api/stats/ads",
        "/ptracking",
        "/get_midroll_info",
        "/youtubei/v1/log_event",
    )

    fun isAdOrTrackerUrl(url: String?): Boolean {
        if (url.isNullOrBlank()) return false
        val lower = url.lowercase()
        if (AD_HOST_KEYWORDS.any { lower.contains(it) }) return true
        if (AD_PATH_KEYWORDS.any { lower.contains(it) }) return true
        if (lower.contains("googlevideo.com/videoplayback") &&
            (lower.contains("&oad=") || lower.contains("?oad=") ||
                lower.contains("&ctier=l") || lower.contains("&adformat="))
        ) {
            return true
        }
        return false
    }

    /**
     * Strips transient MSE chunking params (`range`, `rn`, `rbuf`, `ump`, `srfvp`, `alr`) while
     * preserving signed YouTube query parameters so direct HTTP download returns a full file.
     */
    fun cleanVideoPlaybackUrl(url: String, stripUmp: Boolean = true): String {
        val raw = url.trim()
        if (!raw.contains("videoplayback")) return raw
        val qIdx = raw.indexOf('?')
        if (qIdx < 0) return raw
        val base = raw.substring(0, qIdx)
        val query = raw.substring(qIdx + 1)
        val dropKeys = buildSet {
            add("range")
            add("rn")
            add("rbuf")
            add("alr")
            if (stripUmp) {
                add("ump")
                add("srfvp")
            }
        }
        val kept = query.split('&').filter { part ->
            val key = part.substringBefore('=').lowercase()
            key.isNotEmpty() && key !in dropKeys
        }
        return if (kept.isEmpty()) base else "$base?${kept.joinToString("&")}"
    }

    /**
     * Inspects container magic bytes so HTML pages, error JSON, or UMP protobuf blobs are
     * rejected immediately before hitting MediaPlayer or MediaExtractor.
     */
    fun detectAudioExtension(header: ByteArray, size: Int = header.size): String? {
        if (size < 12) return null
        // ISO BMFF / MP4 / M4A: bytes 4..7 == "ftyp"
        if (header[4] == 'f'.code.toByte() &&
            header[5] == 't'.code.toByte() &&
            header[6] == 'y'.code.toByte() &&
            header[7] == 'p'.code.toByte()
        ) {
            return "m4a"
        }
        // WebM / Matroska EBML header: 0x1A 0x45 0xDF 0xA3
        if ((header[0].toInt() and 0xFF) == 0x1A &&
            (header[1].toInt() and 0xFF) == 0x45 &&
            (header[2].toInt() and 0xFF) == 0xDF &&
            (header[3].toInt() and 0xFF) == 0xA3
        ) {
            return "webm"
        }
        // Ogg / Opus: "OggS"
        if (header[0] == 'O'.code.toByte() &&
            header[1] == 'g'.code.toByte() &&
            header[2] == 'g'.code.toByte() &&
            header[3] == 'S'.code.toByte()
        ) {
            return "ogg"
        }
        // MP3 ID3 or MPEG frame sync
        if ((header[0] == 'I'.code.toByte() && header[1] == 'D'.code.toByte() && header[2] == '3'.code.toByte()) ||
            ((header[0].toInt() and 0xFF) == 0xFF && (header[1].toInt() and 0xE0) == 0xE0)
        ) {
            return "mp3"
        }
        // RIFF / WAV
        if (header[0] == 'R'.code.toByte() &&
            header[1] == 'I'.code.toByte() &&
            header[2] == 'F'.code.toByte() &&
            header[3] == 'F'.code.toByte()
        ) {
            return "wav"
        }
        // fLaC
        if (header[0] == 'f'.code.toByte() &&
            header[1] == 'L'.code.toByte() &&
            header[2] == 'a'.code.toByte() &&
            header[3] == 'C'.code.toByte()
        ) {
            return "flac"
        }
        return null
    }

    fun cleanWebPageTitle(rawTitle: String?, fallback: String = "YouTube Music Track"): String {
        val cleaned = (rawTitle ?: "")
            .replace(" - YouTube Music", "")
            .replace(" - YouTube", "")
            .trim()
        return cleaned.ifBlank { fallback }
    }

    fun emptyBlockedResponse(): WebResourceResponse =
        WebResourceResponse("text/plain", "utf-8", ByteArrayInputStream(ByteArray(0)))

    const val AD_SKIP_MUTE_JS: String = """
        (function() {
          try {
            var styleId = 'nqdj-adblock-css';
            if (!document.getElementById(styleId) && document.head) {
              var st = document.createElement('style');
              st.id = styleId;
              st.textContent = 'ytmusic-mealbar-promo-renderer, .ytp-ad-module, .ad-showing .video-ads, ytm-promoted-sparkles-web-renderer, ytm-companion-slot-renderer { display: none !important; }';
              document.head.appendChild(st);
            }
            var skip = document.querySelector('.ytp-ad-skip-button, .ytp-skip-ad-button, .ytp-ad-skip-button-modern');
            if (skip) skip.click();
            var promoDismiss = document.querySelector('yt-button-renderer[aria-label="No thanks"], tp-yt-paper-dialog #dismiss-button');
            if (promoDismiss) promoDismiss.click();
          } catch (e) {}
        })();
    """

    /**
     * Checks local disk cache for an already downloaded valid track for [videoId].
     */
    fun findCachedFile(context: Context, videoId: String): File? {
        val dir = File(context.cacheDir, "ytm_streams")
        if (!dir.exists()) return null
        val exts = listOf("m4a", "mp4", "webm", "ogg", "mp3")
        for (ext in exts) {
            val f = File(dir, "yt_$videoId.$ext")
            if (f.exists() && f.length() > 8192L) return f
        }
        return null
    }

    /**
     * Downloads a resolved `googlevideo.com/videoplayback` URL to [dir]/yt_<videoId>.<ext>,
     * verifying container magic bytes so corrupt/UMP/HTML responses fail fast.
     */
    suspend fun downloadAudioStreamToCache(
        urlString: String,
        context: Context,
        videoId: String,
        referer: String = "https://music.youtube.com/",
        userAgent: String = MOBILE_CHROME_UA,
    ): File? = withContext(Dispatchers.IO) {
        val cleanUrl = cleanVideoPlaybackUrl(urlString, stripUmp = true)
        val dir = File(context.cacheDir, "ytm_streams").apply { mkdirs() }
        val tmp = File(dir, "yt_${videoId}.tmp")
        var conn: HttpURLConnection? = null
        try {
            val cookies = runCatching { CookieManager.getInstance().getCookie(cleanUrl) }.getOrNull()
            conn = (URL(cleanUrl).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 7000
                readTimeout = 25000
                instanceFollowRedirects = true
                setRequestProperty("User-Agent", userAgent)
                setRequestProperty("Referer", referer)
                setRequestProperty("Origin", referer.trimEnd('/'))
                setRequestProperty("Accept", "*/*")
                if (!cookies.isNullOrBlank()) setRequestProperty("Cookie", cookies)
            }
            if (conn.responseCode !in 200..299) return@withContext null

            BufferedInputStream(conn.inputStream).use { input ->
                val header = ByteArray(16)
                var headerRead = 0
                while (headerRead < 16) {
                    val r = input.read(header, headerRead, 16 - headerRead)
                    if (r <= 0) break
                    headerRead += r
                }
                val ext = detectAudioExtension(header, headerRead) ?: return@withContext null

                FileOutputStream(tmp).use { out ->
                    out.write(header, 0, headerRead)
                    val buf = ByteArray(16384)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        out.write(buf, 0, n)
                    }
                }
                if (tmp.length() <= 8192L) {
                    tmp.delete()
                    return@withContext null
                }
                val finalFile = File(dir, "yt_$videoId.$ext")
                if (finalFile.exists()) finalFile.delete()
                if (tmp.renameTo(finalFile)) finalFile else tmp
            }
        } catch (_: Throwable) {
            runCatching { tmp.delete() }
            null
        } finally {
            conn?.disconnect()
        }
    }

    /**
     * Resolves a YouTube / YouTube Music [videoIdOrUrl] into a locally cached playable audio file
     * automatically and invisibly on-device using Chromium WebView + ad-blocker + dual-pass extraction.
     */
    suspend fun resolveAndCacheAudioFile(
        context: Context,
        videoIdOrUrl: String,
    ): File? {
        val vid = NqDjStandaloneAi.extractYouTubeVideoId(videoIdOrUrl) ?: return null
        findCachedFile(context, vid)?.let { return it }

        inMemoryCache[vid]?.let { cachedPath ->
            val f = File(cachedPath)
            if (f.exists() && f.length() > 8192L) return f
        }

        // Fast HTTP shortcut if public Piped already returns clean audio quickly
        return resolveMutex.withLock {
            findCachedFile(context, vid)?.let { return@withLock it }

            // Pass 1: Embedded Chromium music.youtube.com (clean M4A / WebM audio intercept)
            val pass1 = resolveViaHiddenWebView(
                context = context,
                videoId = vid,
                targetUrl = "https://music.youtube.com/watch?v=$vid",
                disableMediaSource = false,
                timeoutMs = 7500L,
            )
            if (pass1 != null) {
                inMemoryCache[vid] = pass1.absolutePath
                return@withLock pass1
            }

            // Pass 2: Mobile YouTube with MediaSource disabled -> forces progressive direct <video src> MP4 (itag=18, ZERO UMP!)
            val pass2 = resolveViaHiddenWebView(
                context = context,
                videoId = vid,
                targetUrl = "https://m.youtube.com/watch?v=$vid",
                disableMediaSource = true,
                timeoutMs = 9000L,
            )
            if (pass2 != null) {
                inMemoryCache[vid] = pass2.absolutePath
                return@withLock pass2
            }

            null
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private suspend fun resolveViaHiddenWebView(
        context: Context,
        videoId: String,
        targetUrl: String,
        disableMediaSource: Boolean,
        timeoutMs: Long,
    ): File? {
        val candidateUrl = CompletableDeferred<String?>()
        val mainHandler = Handler(Looper.getMainLooper())
        var webView: WebView? = null
        val seenUrls = java.util.Collections.synchronizedSet(HashSet<String>())

        try {
            withContext(Dispatchers.Main) {
                val cm = CookieManager.getInstance()
                cm.setAcceptCookie(true)
                val wv = BackgroundPlayWebView(context.applicationContext).apply {
                    keepAliveInBackground = true
                }
                cm.setAcceptThirdPartyCookies(wv, true)
                wv.settings.apply {
                    javaScriptEnabled = true
                    domStorageEnabled = true
                    mediaPlaybackRequiresUserGesture = false
                    mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
                    userAgentString = MOBILE_CHROME_UA
                }

                val jsBridge = object {
                    @JavascriptInterface
                    fun onDirectMediaUrl(url: String) {
                        val trimmed = url.trim()
                        if (trimmed.startsWith("https://") &&
                            trimmed.contains("videoplayback") &&
                            !isAdOrTrackerUrl(trimmed) &&
                            seenUrls.add(trimmed)
                        ) {
                            candidateUrl.complete(trimmed)
                        }
                    }
                }
                wv.addJavascriptInterface(jsBridge, "NqDjBridge")

                val pollTask = object : Runnable {
                    override fun run() {
                        if (candidateUrl.isCompleted || webView == null) return
                        wv.evaluateJavascript(
                            """
                            (function() {
                              $AD_SKIP_MUTE_JS
                              var els = document.querySelectorAll('video, audio');
                              for (var i = 0; i < els.length; i++) {
                                var el = els[i];
                                el.muted = true;
                                el.volume = 0;
                                if (el.paused) { try { el.play().catch(function(){}); } catch(e){} }
                                var s = el.currentSrc || el.src || '';
                                if (s.indexOf('googlevideo.com/videoplayback') !== -1 && s.indexOf('blob:') !== 0) {
                                  NqDjBridge.onDirectMediaUrl(s);
                                }
                              }
                            })();
                            """.trimIndent(),
                            null,
                        )
                        mainHandler.postDelayed(this, 450L)
                    }
                }

                wv.webViewClient = object : WebViewClient() {
                    override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                        if (disableMediaSource) {
                            view?.evaluateJavascript(
                                "try { Object.defineProperty(window, 'MediaSource', { value: undefined, writable: true, configurable: true }); } catch(e) {}",
                                null,
                            )
                        }
                    }

                    override fun onPageFinished(view: WebView?, url: String?) {
                        mainHandler.post(pollTask)
                    }

                    override fun shouldInterceptRequest(
                        view: WebView?,
                        request: WebResourceRequest?,
                    ): WebResourceResponse? {
                        val reqUrl = request?.url?.toString() ?: return null
                        if (isAdOrTrackerUrl(reqUrl)) {
                            return emptyBlockedResponse()
                        }
                        if (reqUrl.contains("googlevideo.com/videoplayback")) {
                            val lower = reqUrl.lowercase()
                            val isAudio = lower.contains("mime=audio") || lower.contains("mime%3daudio")
                            val isProgressiveMp4 = (lower.contains("itag=18") || lower.contains("mime=video%2fmp4")) && disableMediaSource
                            if ((isAudio || isProgressiveMp4) && seenUrls.add(reqUrl)) {
                                candidateUrl.complete(reqUrl)
                            }
                        }
                        return null
                    }
                }

                webView = wv
                wv.loadUrl(targetUrl)
                mainHandler.postDelayed(pollTask, 800L)
            }

            val captured = withTimeoutOrNull(timeoutMs) { candidateUrl.await() } ?: return null
            val referer = try {
                val u = URI(targetUrl)
                "${u.scheme}://${u.host}/"
            } catch (_: Throwable) {
                "https://music.youtube.com/"
            }
            return downloadAudioStreamToCache(
                urlString = captured,
                context = context,
                videoId = videoId,
                referer = referer,
                userAgent = MOBILE_CHROME_UA,
            )
        } finally {
            withContext(Dispatchers.Main) {
                mainHandler.removeCallbacksAndMessages(null)
                runCatching {
                    webView?.stopLoading()
                    webView?.loadUrl("about:blank")
                    webView?.removeJavascriptInterface("NqDjBridge")
                    webView?.destroy()
                }
                webView = null
            }
        }
    }
}

/**
 * Custom WebView subclass enabling Brave-style background audio/playback even when the View
 * goes offscreen or the user switches tabs inside NQ DJ.
 */
class BackgroundPlayWebView(context: Context) : WebView(context) {
    var keepAliveInBackground: Boolean = true

    override fun onWindowVisibilityChanged(visibility: Int) {
        super.onWindowVisibilityChanged(if (keepAliveInBackground) View.VISIBLE else visibility)
    }
}
