/**
 * NQ DJ desktop app.
 *
 * Starts the Python backend on a free local port (it also serves the built UI), waits until it
 * answers, then shows the booth in a native window. Closing the window stops the backend.
 * Everything stays on this machine: the window only ever loads http://127.0.0.1:<port>.
 */

const { app, BrowserWindow, dialog, powerSaveBlocker, screen, session, shell } = require("electron");
const { spawn, execFile } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const net = require("node:net");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..");
const BACKEND = path.join(ROOT, "backend");
const UI = path.join(ROOT, "frontend", "dist");
const ICON = path.join(__dirname, "icon.png");
const PYTHON = process.platform === "win32"
  ? path.join(BACKEND, ".venv", "Scripts", "python.exe")
  : path.join(BACKEND, ".venv", "bin", "python");
const START_TIMEOUT_MS = 120_000; // first start imports the audio analysis stack: allow for a cold disk

let backend = null;
let win = null;
let origin = "";
let quitting = false;
let started = false; // the booth is up: from here on a backend crash must not end the music
const crashes = [];
const backendLog = [];

// A DJ app must be able to make sound without a click first (voice greeting, AUTO resume).
app.commandLine.appendSwitch("autoplay-policy", "no-user-gesture-required");

// A fixed port keeps the page origin the same on every launch, so the booth's saved preferences
// (volume, sound profile, panel sizes) survive a restart. If it is taken, any free port will do.
const HOME_PORT = 47815;

function freePort(preferred = HOME_PORT) {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", (err) => (preferred ? resolve(freePort(0)) : reject(err)));
    srv.listen(preferred, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

function ping(url) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: 2000 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function waitForBackend(url) {
  const deadline = Date.now() + START_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (!backend) throw new Error("The NQ DJ backend stopped while starting.\n\n" + backendLog.slice(-12).join(""));
    if (await ping(url)) return;
    await new Promise((r) => setTimeout(r, 400));
  }
  throw new Error("The NQ DJ backend did not answer in time.\n\n" + backendLog.slice(-12).join(""));
}

function startBackend(port) {
  backend = spawn(PYTHON, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(port), "--log-level", "warning"], {
    cwd: BACKEND,
    env: { ...process.env, NQDJ_FRONTEND_DIR: UI, NQDJ_EDGE_TTS: "1", PYTHONUNBUFFERED: "1" },
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
  });
  const keep = (chunk) => {
    backendLog.push(chunk.toString());
    if (backendLog.length > 200) backendLog.shift();
  };
  backend.stdout.on("data", keep);
  backend.stderr.on("data", keep);
  backend.on("exit", (code) => {
    backend = null;
    if (quitting) return;
    // The page does the mixing, so the song plays on while the backend comes back. Give up only when it
    // keeps falling over.
    const now = Date.now();
    crashes.push(now);
    if (started && crashes.filter((t) => now - t < 10 * 60_000).length <= 3) {
      console.log(`backend stopped (code ${code}): starting it again`);
      setTimeout(() => {
        if (!quitting && !backend) startBackend(port);
      }, 1500);
      return;
    }
    if (win && !win.isDestroyed()) {
      dialog.showErrorBox("NQ DJ", `The backend stopped (code ${code}).\n\n${backendLog.slice(-12).join("")}`);
      app.quit();
    }
  });
}

function stopBackend() {
  const child = backend;
  backend = null;
  if (!child || child.exitCode !== null) return;
  if (process.platform === "win32") {
    // Kill the whole tree: library scans run in worker processes.
    execFile("taskkill", ["/pid", String(child.pid), "/T", "/F"], () => undefined);
  } else {
    child.kill("SIGTERM");
  }
}

const SPLASH = "data:text/html;charset=utf-8," + encodeURIComponent(`<!doctype html><html><head><meta charset="utf-8"><title>NQ DJ</title>
<style>html,body{height:100%;margin:0;background:#050709;color:#e8edf2;font:600 13px "Segoe UI",system-ui,sans-serif;display:flex;align-items:center;justify-content:center}
.b{text-align:center}.l{font-size:44px;font-weight:700;letter-spacing:.1em;color:#ffb000}.l span{color:#00e5ff}
.s{margin-top:14px;color:#7f8c9b;letter-spacing:.18em;font-size:11px}
.r{width:54px;height:54px;margin:26px auto 0;border-radius:50%;border:3px solid #212934;border-top-color:#ffb000;border-right-color:#00e5ff;animation:t 1s linear infinite}
@keyframes t{to{transform:rotate(360deg)}}@media (prefers-reduced-motion:reduce){.r{animation:none}}</style></head>
<body><div class="b"><div class="l">NQ<span>DJ</span></div><div class="s">OPEN-FORMAT AI DJ &middot; VIDEO MIX &middot; WORLD-GENRE BRAIN</div><div class="r"></div></div></body></html>`);

function createWindow() {
  win = new BrowserWindow({
    width: 1500,
    height: 940,
    minWidth: 980,
    minHeight: 680,
    show: true,
    backgroundColor: "#050709",
    title: "NQ DJ",
    icon: fs.existsSync(ICON) ? ICON : undefined,
    autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, backgroundThrottling: false },
  });
  win.setMenuBarVisibility(false);
  // On a laptop-sized screen every pixel counts: open maximised.
  const area = screen.getPrimaryDisplay().workAreaSize;
  if (area.height < 980 || area.width < 1540) win.maximize();
  win.show();
  win.focus();
  // Artist / source links open in the real browser, never inside the booth.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) void shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (origin && !url.startsWith(origin) && !url.startsWith("data:")) {
      e.preventDefault();
      if (/^https?:\/\//i.test(url)) void shell.openExternal(url);
    }
  });
  // Minimised, the page must keep running (the mix plays on) but it has nothing to draw: tell it so.
  const setMinimised = (on) => {
    if (win && !win.isDestroyed()) void win.webContents.executeJavaScript(`document.documentElement.dataset.minimised = "${on ? 1 : 0}"`).catch(() => undefined);
  };
  win.on("minimize", () => setMinimised(true));
  win.on("hide", () => setMinimised(true));
  win.on("restore", () => setMinimised(false));
  win.on("show", () => setMinimised(false));
  // While music sounds, the computer does not fall asleep, minimised or not. The screen may still go dark.
  let awake = null;
  win.webContents.on("audio-state-changed", ({ audible }) => {
    if (audible && awake === null) awake = powerSaveBlocker.start("prevent-app-suspension");
    if (!audible && awake !== null) {
      powerSaveBlocker.stop(awake);
      awake = null;
    }
  });
  win.on("closed", () => {
    if (awake !== null) powerSaveBlocker.stop(awake);
    win = null;
  });
  return win;
}

async function main() {
  if (!fs.existsSync(PYTHON)) {
    dialog.showErrorBox("NQ DJ", `Python environment not found:\n${PYTHON}\n\nCreate it once (see README):\ncd backend\npython -m venv .venv\n.venv\\Scripts\\pip install -r requirements.txt`);
    return app.quit();
  }
  if (!fs.existsSync(path.join(UI, "index.html"))) {
    dialog.showErrorBox("NQ DJ", `The app screen has not been built yet:\n${UI}\n\nBuild it once:\ncd frontend\nnpm install\nnpm run build`);
    return app.quit();
  }

  // The microphone (voice mode) is allowed for the booth only; everything else is refused.
  const ours = (url) => !!origin && String(url || "").startsWith(origin);
  session.defaultSession.setPermissionRequestHandler((wc, permission, cb) => cb(permission === "media" && ours(wc.getURL())));
  session.defaultSession.setPermissionCheckHandler((_wc, permission, requestingOrigin) => permission === "media" && ours(requestingOrigin));

  createWindow();
  await win.loadURL(SPLASH);
  try {
    const port = await freePort();
    origin = `http://127.0.0.1:${port}`;
    startBackend(port);
    await waitForBackend(`${origin}/api/health`);
    if (win && !win.isDestroyed()) {
      await win.loadURL(`${origin}/`);
      if (!win.isDestroyed()) {
        win.show();
        win.focus();
      }
    }
    started = true;
    console.log(`NQ DJ ready at ${origin}`);
    // Support aid: NQDJ_SCREENSHOT=<file.png> saves what the window shows a few seconds after start.
    const shot = process.env.NQDJ_SCREENSHOT;
    if (shot) {
      setTimeout(async () => {
        try {
          if (win && !win.isDestroyed()) fs.writeFileSync(shot, (await win.webContents.capturePage()).toPNG());
          console.log(`screenshot saved: ${shot}`);
        } catch (err) {
          console.log(`screenshot failed: ${err}`);
        }
      }, Number(process.env.NQDJ_SCREENSHOT_DELAY_MS) || 5000);
    }
  } catch (err) {
    dialog.showErrorBox("NQ DJ could not start", String(err && err.message ? err.message : err));
    app.quit();
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.show();
      win.focus();
    }
  });
  app.setAppUserModelId("dev.criterio.nqdj");
  app.whenReady().then(main);
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", () => {
    quitting = true;
    stopBackend();
  });
  process.on("exit", stopBackend);
}
