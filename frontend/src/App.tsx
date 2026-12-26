import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, connectEvents, type CommandResult } from "./api";
import { AutoDJ } from "./audio/autodj";
import { BeatLock } from "./audio/beatlock";
import { Deck } from "./audio/deck";
import { Engine, type SoundProfile } from "./audio/engine";
import { MixRecorder, readTape, type MixTape } from "./audio/recorder";
import { SOUND_PADS, Soundboard } from "./audio/soundboard";
import { AIPanel, EVOLUTION_EVENT } from "./components/AIPanel";
import { DeckView } from "./components/DeckView";
import { HelpOverlay } from "./components/HelpOverlay";
import { Library, type LibraryTab } from "./components/Library";
import { Mascot, type MascotMood } from "./components/Mascot";
import { Mixer } from "./components/Mixer";
import { MoodPicker, type MoodChoice } from "./components/MoodPicker";
import { NameModal } from "./components/NameModal";
import { Splitter } from "./components/Splitter";
import { TopBar } from "./components/TopBar";
import { VideoStage } from "./components/VideoStage";
import { useMediaSession, useWakeLock } from "./audio/nowplaying";
import { loadPrefs, savePrefs } from "./prefs";
import { useStore } from "./store";
import type { AlbumGroup, AlbumSessionStatus, BoothMode, MoodStatus, EvolutionStatus, BoothMomentum, ChatMessage, Decision, DeckId, DJPersona, Health, NextChoiceCard, OrderShape, OrderStatus, Phase, QueueTuner, RadioStatus, SamplerMode, ServerEvent, TrackSummary } from "./types";

const AMBER = "#ffb000";
const CYAN = "#00e5ff";

let rigSingleton: ReturnType<typeof createRig> | null = null;

function createRig() {
  const engine = new Engine(44100);
  const decks: Record<DeckId, Deck> = { A: new Deck("A", engine), B: new Deck("B", engine) };
  const soundboard = new Soundboard(engine, decks);
  const auto = new AutoDJ(engine, decks, soundboard);
  const prefs = loadPrefs();
  auto.setVoice(prefs.voice);
  if (prefs.voice && prefs.fm) auto.setFm(true);
  engine.setVolume(prefs.volume);
  engine.setSound(prefs.sound);
  const recorder = new MixRecorder(engine);
  const lock = new BeatLock(engine, decks);
  // The live (outgoing) deck leads; the other one follows its kicks.
  lock.leader = () => auto.store.get().live ?? (decks.A.playing && !decks.B.playing ? "A" : decks.B.playing && !decks.A.playing ? "B" : "A");
  window.setInterval(() => {
    const autoSt = auto.store.get();
    const mixing = autoSt.status === "mixing" || autoSt.manualMix;
    Deck.syncAutoStems(decks.A, decks.B, mixing);
    Deck.syncAutoPitchDecks(decks.A, decks.B, autoSt.live, mixing);
  }, 250);
  const rig = { engine, decks, auto, recorder, lock, soundboard };
  if (import.meta.env.DEV) (window as unknown as { __nqdj: typeof rig }).__nqdj = rig; // dev-only test hook
  return rig;
}

export default function App() {
  const rig = useMemo(() => (rigSingleton ??= createRig()), []);
  const { engine, decks, auto, recorder, lock, soundboard } = rig;
  const autoState = useStore(auto.store);
  const a = useStore(decks.A.store);
  const b = useStore(decks.B.store);

  const [tracks, setTracks] = useState<TrackSummary[]>([]);
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [wsUp, setWsUp] = useState(false);
  const [phase, setPhase] = useState<Phase | null>(null);
  const [scan, setScan] = useState<{ running: boolean; done: number; total: number; current: string } | null>(null);
  const [crossfader, setCrossfader] = useState(0.5);
  const [rec, setRec] = useState({ on: false, s: 0, bytes: 0 });
  const [toast, setToast] = useState<string | null>(null);
  const saved = useMemo(loadPrefs, []);
  const [autoMatch, setAutoMatch] = useState(saved.autoMatch);
  const [volume, setVolume] = useState(saved.volume);
  const [sound, setSound] = useState<SoundProfile>(saved.sound);
  const [help, setHelp] = useState(false);
  const [playedTick, setPlayedTick] = useState(0);
  const [listener, setListener] = useState("");
  const [askName, setAskName] = useState(false);
  const [moodMode, setMoodMode] = useState<MoodStatus | null>(null);
  const [moodPicker, setMoodPicker] = useState<"closed" | "ask" | "check-in">("closed");
  const moodCheckedAt = useRef(0);
  const [listening, setListening] = useState(false);
  const [talking, setTalking] = useState(false);
  const toggleAutoRef = useRef<() => void>(() => undefined);
  const [upload, setUpload] = useState<number | null>(null);
  const [broken, setBroken] = useState<{ title: string; error: string }[]>([]);
  const [sourceStatus, setSourceStatus] = useState<Record<string, { stage: string; error?: string; track_id?: number; title?: string }>>({});
  const [radio, setRadio] = useState<RadioStatus | null>(null);
  const [order, setOrder] = useState<OrderStatus | null>(null);
  const [tuner, setTuner] = useState<QueueTuner>("balanced");
  const [persona, setPersona] = useState<DJPersona>("auto");
  const [album, setAlbum] = useState<AlbumSessionStatus | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [momentum, setMomentum] = useState<BoothMomentum | null>(null);
  const [choices, setChoices] = useState<NextChoiceCard[]>([]);
  const [hypeFlash, setHypeFlash] = useState(false);
  const [rouletteSpinning, setRouletteSpinning] = useState(false);
  const [boothMode, setBoothMode] = useState<BoothMode>("dj");
  const [videoReadyTick, setVideoReadyTick] = useState(0);
  const stationKey = useRef<string>("");
  const pendingAsk = useRef<string | null>(null); // a requested artist whose first song is still downloading
  const [tape, setTape] = useState<MixTape | null>(null); // the last recording, not taught yet
  const toastTimer = useRef<number | null>(null);
  const appRef = useRef<HTMLDivElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  const notify = useCallback((msg: string) => {
    setToast(msg);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 4000);
  }, []);

  const loadLibrary = useCallback(() => {
    api.library().then(setTracks).catch(() => undefined);
    api.libraryErrors()
      .then((l) => setBroken(l.map((t) => ({ title: t.title, error: (t as unknown as { error: string }).error }))))
      .catch(() => undefined);
  }, []);

  // Start the ears once audio is allowed (first click), and follow the MATCH toggle (disabled in Album Mode).
  useEffect(() => {
    lock.enabled = (autoMatch || auto.store.get().enabled) && !autoState.album?.active;
  }, [autoMatch, lock, auto, autoState.enabled, autoState.album?.active]);

  useEffect(() => {
    loadLibrary();
    api.health().then((h) => {
      setHealth(h);
      setPhase(h.phase);
      auto.applyServerSettings(h); // the server remembers MIX and FLAIR across reloads
      if (h.tuner) setTuner(h.tuner);
      if (h.persona) setPersona(h.persona);
      if (h.album) {
        setAlbum(h.album);
        auto.setAlbum(h.album);
      }
      if (h.momentum) setMomentum(h.momentum);
      setListener(h.listener ?? "");
      if (h.needs_name) setAskName(true); // first run on this machine: NQ DJ asks who is listening
    }).catch(() => notify("NQ DJ backend not reachable - start it (see README) or use the desktop app"));
    api.decisions().then(setDecisions).catch(() => undefined);
    api.order().then(setOrder).catch(() => undefined);
    api.chatHistory().then(setChatMessages).catch(() => undefined);
    void soundboard.syncLearning();
    return connectEvents((e: ServerEvent) => {
      switch (e.type) {
        case "decision":
          setDecisions((d) => [e.decision, ...d].slice(0, 200));
          break;
        case "evolution":
          // The learning panel listens for this so its numbers move as the DJ checks itself.
          window.dispatchEvent(new CustomEvent<EvolutionStatus>(EVOLUTION_EVENT, { detail: e }));
          break;
        case "scan_started":
          setScan({ running: true, done: 0, total: e.total, current: "" });
          break;
        case "scan_progress":
          setScan({ running: true, done: e.done, total: e.total, current: e.current });
          if (e.done % 5 === 0) loadLibrary();
          break;
        case "scan_finished":
          setScan(null);
          loadLibrary();
          api.order().then(setOrder).catch(() => undefined); // new tracks get a place in the plan
          api.health().then(setHealth).catch(() => undefined);
          if (!e.quiet) notify(e.error ? `Scan failed: ${e.error}` : `Scan done: ${e.analysed ?? 0} analysed, ${e.failed ?? 0} failed`);
          break;
        case "phase":
          setPhase(e.phase);
          break;
        case "set_started":
          setPhase(e.phase);
          setPlayedTick((n) => n + 1);
          break;
        case "played":
          setPlayedTick((n) => n + 1);
          break;
        case "profile":
          setListener(e.name);
          break;
        case "hello":
          setPhase(e.phase);
          break;
        case "source_progress": {
          setSourceStatus((s) => ({ ...s, [e.id]: { stage: e.stage, error: e.error, track_id: e.track_id, title: e.title } }));
          const srcLabel = e.source === "tiktok" ? "TikTok" : e.source === "youtube" ? "YouTube Music" : "Audius";
          if (e.stage === "done") notify(`Added from ${srcLabel}: ${e.title ?? e.id}`);
          if (e.stage === "error") notify(`${srcLabel}: could not add ${e.title ?? e.id} - ${e.error}`);
          break;
        }
        case "radio": {
          const { type: _t, ...status } = e;
          void _t;
          setRadio((prev) => {
            const asked = status.ready_ids?.[0];
            if (pendingAsk.current && pendingAsk.current === status.query && asked) {
              pendingAsk.current = null; // what the listener asked for has arrived: bring it in now
              setTimeout(() => void auto.mixInTrack(asked), 50);
            } else if ((prev?.ready ?? 0) === 0 && status.ready > 0) {
              setTimeout(() => void auto.replan(), 50);
            }
            return status;
          });
          break;
        }
        case "order": {
          const { type: _t, ...status } = e;
          void _t;
          setOrder(status);
          break;
        }
        case "library_change":
          if (e.added.length) notify(`New music found: ${e.added.slice(0, 3).join(", ")}${e.added.length > 3 ? ` +${e.added.length - 3} more` : ""}`);
          break;
        case "mix_style":
          auto.applyServerSettings({ mix_style: e.mix_style });
          break;
        case "flair":
          auto.applyServerSettings({ flair: e.flair });
          break;
        case "album": {
          const { type: _t, ...st } = e;
          void _t;
          setAlbum(st);
          auto.setAlbum(st);
          break;
        }
        case "tuner":
          setTuner(e.tuner);
          break;
        case "mood": {
          const { type: _t, ...st } = e;
          void _t;
          setMoodMode(st);
          break;
        }
        case "persona":
          setPersona(e.persona);
          break;
        case "like":
          setTracks((prev) => prev.map((t) => (t.id === e.track_id ? { ...t, liked: e.liked } : t)));
          break;
        case "chat":
          setChatMessages((prev) => (prev.some((m) => m.id === e.message.id) ? prev : [...prev, e.message].slice(-40)));
          break;
        case "momentum": {
          const { type: _t, ...mom } = e;
          void _t;
          setMomentum(mom);
          if (mom.newly_unlocked?.length) {
            notify(`UNLOCKED: ${mom.newly_unlocked.map((m) => m.label).join(", ")}`);
            setHypeFlash(true);
            window.setTimeout(() => setHypeFlash(false), 3000);
          }
          break;
        }
        case "video_ready":
          setVideoReadyTick((n) => n + 1);
          break;
        case "video_error":
          setVideoReadyTick((n) => n + 1);
          break;
      }
    }, setWsUp);
  }, [loadLibrary, notify, auto, soundboard]);

  // Speaker volume + remembered preferences.
  useEffect(() => {
    engine.setVolume(volume);
  }, [engine, volume]);
  useEffect(() => {
    savePrefs({ voice: autoState.voiceOn, autoMatch, volume, fm: autoState.fm, sound });
  }, [autoState.voiceOn, autoState.fm, autoMatch, volume, sound]);
  useEffect(() => {
    engine.setSound(sound);
  }, [engine, sound]);

  // The avatar talks for about as long as the line takes to say.
  useEffect(() => {
    const line = autoState.lastVoice;
    if (!line) return;
    setTalking(true);
    const id = window.setTimeout(() => setTalking(false), 1500 + line.text.split(/\s+/).length * 380);
    return () => clearTimeout(id);
  }, [autoState.lastVoice]);

  // Equal-power crossfader.
  useEffect(() => {
    const t = engine.now;
    decks.A.xfade.gain.setTargetAtTime(Math.cos((crossfader * Math.PI) / 2), t, 0.01);
    decks.B.xfade.gain.setTargetAtTime(Math.sin((crossfader * Math.PI) / 2), t, 0.01);
  }, [crossfader, engine, decks]);

  // Recorder clock.
  useEffect(() => {
    if (!rec.on) return;
    const id = setInterval(() => setRec({ on: true, s: recorder.seconds, bytes: recorder.bytes }), 500);
    return () => clearInterval(id);
  }, [rec.on, recorder]);

  // Keyboard: space = play/pause live deck, Q/W = cue A/B, 1..0, Z..B and S..H = soundboard pads,
  // Shift+A = AUTO, M = mix now, N = pick another, ? = shortcut list.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName) || el.isContentEditable) return;
      if (e.key === "Escape") return setHelp(false);
      if (e.ctrlKey || e.metaKey || e.altKey) return; // leave browser / OS shortcuts alone
      if (e.key === "?") {
        e.preventDefault();
        return setHelp((v) => !v);
      }
      if (e.code === "Space") {
        e.preventDefault();
        void engine.resume();
        // The deck that is actually live: AUTO's deck, else whichever one is playing.
        const live = auto.store.get().live;
        const deck = live ? decks[live] : decks.B.playing && !decks.A.playing ? decks.B : decks.A;
        deck.toggle();
        return;
      }
      const k = e.key.toLowerCase();
      if (e.shiftKey) {
        if (k === "a") {
          e.preventDefault();
          toggleAutoRef.current();
        }
        return;
      }
      if (e.repeat) return;
      if (k === "q") decks.A.cue();
      else if (k === "w") decks.B.cue();
      else if (k === "m") void auto.mixNow();
      else if (k === "n") void auto.veto("pick_another");
      else if (k === "r") triggerReload();
      else {
        const pad = SOUND_PADS.find((p) => p.key === k);
        if (pad) {
          e.preventDefault();
          soundboard.trigger(pad.id, "user");
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [engine, decks, auto, soundboard]);

  /** AUDIUS / YOUTUBE tab open = AUTO mixes from that search; LIBRARY tab = your own music. */
  const setStation = async (query: string | null, genre: string | null, source: "audius" | "stream" = "audius") => {
    const key = `${source}|${query ?? ""}|${genre ?? ""}`;
    if (key === stationKey.current) return;
    stationKey.current = key;
    try {
      const st = await api.radioStart(query, genre, source);
      setRadio(st);
      const label = source === "stream" ? "YouTube/TikTok" : "Audius";
      notify(st.ready > 0
        ? `AUTO now mixes from ${label}: ${query ?? `trending ${genre ?? ""}`} (${st.ready} ready)`
        : `Warming up ${label} station: ${query ?? `trending ${genre ?? ""}`}...`);
      if (st.ready > 0) void auto.replan();
    } catch (e) {
      notify((e as Error).message);
    }
  };
  const onLibraryTab = async (tab: LibraryTab) => {
    if (tab === "mine" && radio?.active) {
      stationKey.current = "";
      setRadio(await api.radioStop());
      notify("AUTO now mixes from your library");
      void auto.replan();
    }
  };

  /** SMART ORDER on/off or a new shape: arrange the set from the live track, then re-pick NEXT. */
  const setSmartOrder = async (active: boolean, shape?: OrderShape, pinNextId?: number) => {
    try {
      const live = autoState.live ? decks[autoState.live].track : null;
      const st = await api.setOrder(active, shape ?? null, live?.id ?? null, pinNextId ?? null);
      setOrder(st);
      const arcLabel = st.shape === "auto" ? `AUTO (${st.resolved_shape ?? "journey"})` : st.shape;
      notify(active
        ? `SMART ORDER: ${st.items.length} tracks on the ${arcLabel} arc${st.smooth_pct !== null ? `, ${st.smooth_pct}% smooth mixes` : ""}`
        : "SMART ORDER off - NQ DJ picks track by track");
      if (autoState.enabled) void auto.replan();
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const reorderOrderQueue = async (ids: number[]) => {
    try {
      const st = await api.setOrderQueue(ids);
      setOrder(st);
      if (autoState.enabled) void auto.replan();
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const addFiles = async (files: File[]) => {
    setUpload(0);
    try {
      const r = await api.upload(files, setUpload);
      const bad = r.rejected.length ? ` - skipped ${r.rejected.map((x) => `${x.file} (${x.reason})`).join(", ")}` : "";
      notify(`Added ${r.saved.length} track${r.saved.length === 1 ? "" : "s"}, analysing now${bad}`);
    } catch (e) {
      notify(`Upload failed: ${(e as Error).message}`);
    } finally {
      setUpload(null);
    }
  };

  const loadToDeck = async (deck: Deck, trackId: number) => {
    await engine.resume();
    const liveId = autoState.live;
    if (autoState.enabled) {
      if (deck.id === liveId) return notify("That deck is live - drop onto the other deck to queue it next");
      await auto.manualNext(trackId);
      return;
    }
    try {
      await deck.load(trackId);
      const other = deck === decks.A ? decks.B : decks.A;
      if (autoMatch && other.playing) deck.syncTempo(other); // AUTO MATCH: ready at the master tempo
      await api.override("manual_load", trackId, `loaded on deck ${deck.id}`).catch(() => undefined);
    } catch (e) {
      notify(`Could not load: ${(e as Error).message}`);
    }
  };

  const loadIdle = (trackId: number) => {
    const target = autoState.live ? decks[autoState.live === "A" ? "B" : "A"] : decks.A.playing ? decks.B : decks.A;
    void loadToDeck(target, trackId);
  };

  const mixIn = (trackId: number) => {
    void auto.mixInTrack(trackId).then((style) => {
      if (style === "OPENER") notify("Started set with your track - AUTO DJ active");
      else if (style) notify(`Smoothly mixing in with ${style.replace(/_/g, " ").toUpperCase()}!`);
    }).catch((e: unknown) => notify(`Mix in failed: ${(e as Error).message}`));
  };

  const flashHype = useCallback(() => {
    setHypeFlash(true);
    window.setTimeout(() => setHypeFlash(false), 3000);
  }, []);

  const triggerReload = useCallback(() => {
    void engine.resume();
    if (auto.reloadLive()) {
      flashHype();
      notify("WHEEL UP! Running that drop back!");
    } else {
      notify("Play a track first to reload its drop");
    }
  }, [engine, auto, flashHype, notify]);

  const triggerHypeTap = async () => {
    flashHype();
    try {
      const m = await api.boothEvent({ kind: "hype_tap" });
      setMomentum(m);
    } catch {
      /* ignore */
    }
  };

  const triggerRoulette = async () => {
    if (rouletteSpinning) return;
    setRouletteSpinning(true);
    try {
      const [res] = await Promise.all([
        api.spinRoulette(),
        new Promise((r) => setTimeout(r, 450)),
      ]);
      setTuner(res.tuner);
      setMomentum(res.momentum);
      flashHype();
      notify(`ROULETTE: ${res.label}`);
      if (autoState.enabled) void auto.replan();
      else await auto.enable();
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setRouletteSpinning(false);
    }
  };

  const pickChoice = async (trackId: number) => {
    flashHype();
    await auto.manualNext(trackId);
    notify("Locked in your Next Drop!");
  };
  const toggleAuto = async () => {
    if (autoState.enabled) auto.disable();
    else {
      // Nothing chosen yet: open on new music. FAMILIAR is the way to ask for the songs you know.
      const fresh = !radio?.active && !order?.active && !album?.active && !moodMode?.active && tuner !== "familiar";
      if (!tracks.length && !radio?.active) {
        notify("Finding new music to open with...");
        if (!(await startFresh())) return notify("Library is empty - add music or open the AUDIUS tab");
        await auto.enable();
        return;
      }
      await auto.enable(); // the first song starts straight away, the new music lines up behind it
      if (fresh && await startFresh()) notify("FRESH SESSION: new music is lined up");
    }
  };

  /** Fill the session with new music. False when it is offline: the crate carries on. */
  const startFresh = async (): Promise<boolean> => {
    try {
      const res = await api.startFresh();
      setRadio(res.radio);
      setOrder(res.order);
      stationKey.current = "stream|fresh|";
      if (res.radio.ready > 0) void auto.replan();
      return true;
    } catch {
      return false;
    }
  };

  /** "Play some John Legend": their music (new included) and artists next to them, not one old track. */
  const playRequest = async (query: string) => {
    notify(`DIGGING FOR ${query.toUpperCase()}...`);
    try {
      const res = await api.requestStation(query);
      setMoodMode(null);
      stationKey.current = `stream|${res.label}|`;
      pendingAsk.current = res.first_track_id ? null : res.radio.query;
      setAlbum(null);
      auto.setAlbum(null);
      setRadio(res.radio);
      setOrder(res.order);
      if (res.first_track_id) await auto.mixInTrack(res.first_track_id);
    } catch (e) {
      notify((e as Error).message);
    }
  };

  /** Teach NQ DJ from a recording: the one just made, or any earlier one from disk. */
  const learnTape = async (t: MixTape | null) => {
    if (!t) return notify("That file was not recorded with NQ DJ, so it has no mixes to learn from");
    try {
      const r = await api.learnTape(t);
      setTape(null);
      notify(r.already ? "I already learned from that recording" : `LEARNED ${r.mixes} MIXES: more like that from now on`);
    } catch (e) {
      notify((e as Error).message);
    }
  };
  toggleAutoRef.current = () => void toggleAuto();

  /** Voice mode: NQ DJ works out what was asked (typed or spoken), answers on the mic, and it happens. */
  const runCommand = async (text: string): Promise<CommandResult> => {
    await engine.resume();
    const st = auto.store.get();
    const deck = st.live ? decks[st.live] : decks.A.playing ? decks.A : decks.B.playing ? decks.B : null;
    const r = await api.command(text, deck?.track?.id ?? null, false, st.next?.track.id ?? null);
    // Act first, talk second: the request takes effect now, the spoken answer follows when its
    // audio is ready (or straight away through the browser's own voice if the voice API is down).
    r.spoken = api.say(r.reply.text).catch(() => r.reply).then((line) => auto.say(line)).catch(() => undefined);
    const needsAuto = () => {
      if (!st.enabled) notify("AUTO is off - say \"auto on\" or press AUTO first");
      return st.enabled;
    };
    switch (r.action) {
      case "mix_now": if (needsAuto()) void auto.mixNow(); break;
      case "pick_another": if (needsAuto()) void auto.veto("pick_another"); break;
      case "switch": if (needsAuto()) void auto.switchItUp(); break;
      case "pause": for (const d of [decks.A, decks.B]) if (d.playing) d.pause(); break;
      case "play": {
        const d = deck ?? (decks.A.track ? decks.A : decks.B.track ? decks.B : null);
        if (d && !d.playing) d.play();
        else if (!d) await toggleAuto();
        break;
      }
      case "auto_on": if (!st.enabled) await toggleAuto(); break;
      case "auto_off": if (st.enabled) auto.disable(); break;
      case "fm_on": auto.setFm(true); break;
      case "fm_off": auto.setFm(false); break;
      case "voice_on": auto.setVoice(true); break;
      case "voice_off": auto.setVoice(false); break;
      case "volume": setVolume((v) => Math.min(1, Math.max(0, r.level ?? v + (r.delta ?? 0)))); break;
      case "vibe": if (r.vibe) void auto.setVibe(r.vibe); break;
      case "mood": void afterMoodStart(r); break;
      case "adlib": soundboard.trigger("song_adlib", "user", "voice command ad-lib"); break;
      case "auto_sampler":
        soundboard.setSamplerMode((r.mode as SamplerMode) ?? "auto");
        soundboard.setAuto(true);
        notify(`SMART AUTO SAMPLER: ${((r.mode as SamplerMode) ?? "auto").toUpperCase()}`);
        break;
      case "auto_sampler_off":
        soundboard.setAuto(false);
        notify("AUTO SAMPLER OFF");
        break;
      case "sample_now":
        if (r.mode) soundboard.setSamplerMode(r.mode);
        void soundboard.sampleSong(undefined, "user");
        break;
      case "mix_style":
        if (r.mix_style) void auto.setMixStyle(r.mix_style);
        break;
      case "train_sampler":
        void api.trainSampler().then((res) => {
          soundboard.applyLearned(res.sampler, res.bank);
          notify(`SAMPLER TRAINED (${res.bank.length} HOOKS)`);
        }).catch(() => undefined);
        break;
      case "smart_fade": void auto.smartFadeNow(); break;
      case "fade_out": auto.smartFadeOutActive(4); break;
      case "smart_transition": void auto.smartTransitionNow(); break;
      case "auto_pitch": {
        const leader = st.live ? decks[st.live] : decks.A.playing ? decks.A : decks.B.playing ? decks.B : decks.A;
        const follower = leader === decks.A ? decks.B : decks.A;
        leader.setAutoPitch(true);
        follower.setAutoPitch(true, leader);
        notify("SMART AUTO PITCH ON");
        break;
      }
      case "smart_order": void setSmartOrder(true, (r.shape as OrderShape) ?? "auto"); break;
      case "smart_order_off": void setSmartOrder(false); break;
      case "play_track": if (r.track_id) mixIn(r.track_id); break;
      case "station": if (r.query) void playRequest(r.query); break;
      case "set_name": if (r.name) setListener(r.name); break;
      case "steer":
      case "steer_clear":
        if (r.steer) notify(r.steer.active ? `REQUEST: ${r.steer.summary.toUpperCase()}` : "OPEN LANE: NQ DJ PICKS");
        void auto.steer();
        break;
      case "tuner":
        if (r.tuner) {
          setTuner(r.tuner);
          if (st.enabled) void auto.replan();
        }
        break;
      case "persona":
        if (r.persona) setPersona(r.persona);
        break;
      case "play_album":
        if (r.album) {
          setAlbum(r.album);
          auto.setAlbum(r.album);
        }
        if (r.track_id) void auto.startAlbumPlayback(r.track_id);
        break;
      case "album_mode":
        if (r.album) {
          setAlbum(r.album);
          auto.setAlbum(r.album);
        }
        break;
      case "album_stop":
        setAlbum(null);
        auto.setAlbum(null);
        break;
      case "start_session":
        if (st.enabled) void auto.replan();
        break;
      case "reload":
        triggerReload();
        break;
      case "roulette":
        flashHype();
        if (st.enabled) void auto.replan();
        break;
    }
    return r;
  };

  const startLocalAlbum = async (alb: AlbumGroup, mode: "purist" | "party", startIndex = 0, crossfadeS = 0) => {
    try {
      const st = await api.startAlbum({
        track_ids: alb.tracks.map((t) => t.id),
        title: alb.title,
        artist: alb.artist,
        mode,
        crossfade_s: crossfadeS,
        start_index: startIndex,
      });
      setAlbum(st);
      auto.setAlbum(st);
      const startTid = st.track_ids[st.index] ?? alb.tracks[0]?.id;
      if (startTid) await auto.startAlbumPlayback(startTid);
      notify(`Album: ${alb.title} (${mode.toUpperCase()})`);
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const startOnlineAlbum = async (url: string, title: string, artist: string, mode: "purist" | "party", crossfadeS = 0) => {
    try {
      notify(`Loading album ${title}...`);
      const st = await api.startAlbum({ album_url: url, title, artist, mode, crossfade_s: crossfadeS });
      setAlbum(st);
      auto.setAlbum(st);
      if (st.track_ids[0]) await auto.startAlbumPlayback(st.track_ids[0]);
      notify(`Album: ${st.title ?? title} (${mode.toUpperCase()})`);
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const startCollectionMix = async (
    url: string,
    title: string,
    artist: string,
    kind: "album" | "playlist",
    startIndex = 0,
  ) => {
    try {
      notify(`Pulling ${kind}: ${title || "YouTube Music"}...`);
      const res = await api.startCollectionMix({ url, title, artist, kind, auto_order: true, shape: "auto", start_index: startIndex });
      setAlbum(null);
      auto.setAlbum(null);
      setRadio(res.radio);
      setOrder(res.order);
      stationKey.current = `stream|${res.title}|`;
      if (res.first_track_id) await auto.mixInTrack(res.first_track_id);
      notify(`AUTO MIXING ${res.kind.toUpperCase()}: ${res.title} (${res.track_count} tracks)`);
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const startForYouMix = async () => {
    try {
      notify("Building For You Auto-Mix from your searches & taste...");
      const res = await api.startForYouMix();
      setAlbum(null);
      auto.setAlbum(null);
      setRadio(res.radio);
      setOrder(res.order);
      stationKey.current = `stream|${res.label}|`;
      if (res.first_track_id) await auto.mixInTrack(res.first_track_id);
      notify(`FOR YOU AUTO-MIX: ${res.seeds.slice(0, 2).join(" · ")}`);
    } catch (e) {
      notify((e as Error).message);
    }
  };

  /** 24HR mood mode is on: line up its first track, or let the DJ pick from the mood-filtered crate. */
  const afterMoodStart = async (res: { radio?: RadioStatus; order?: OrderStatus; first_track_id?: number | null;
    mood?: { label: string; tuner: QueueTuner } | null; mood_source?: string | null }) => {
    setAlbum(null);
    auto.setAlbum(null);
    if (res.radio) setRadio(res.radio);
    if (res.order) setOrder(res.order);
    if (res.mood) setTuner(res.mood.tuner);
    if (res.mood_source === "stream" && res.mood) stationKey.current = `stream|24HR ${res.mood.label}|`;
    moodCheckedAt.current = Date.now();
    if (res.first_track_id) await auto.mixInTrack(res.first_track_id);
    else if (auto.store.get().enabled) void auto.replan();
    else await auto.enable();
  };

  const startMood = async (choice: MoodChoice) => {
    notify("Digging for the best tracks for your mood...");
    const res = await api.startMood(choice);
    setMoodMode(res);
    setMoodPicker("closed");
    await afterMoodStart({ ...res, mood_source: res.source });
    notify(`24HR ${res.mood?.label.toUpperCase() ?? ""}: ${res.source === "stream" ? "best of YouTube Music" : "your crate"}`);
  };

  const stopMood = async () => {
    try {
      setMoodMode(await api.stopMood());
      setMoodPicker("closed");
      notify("24HR mode off - the set carries on");
    } catch (e) {
      notify((e as Error).message);
    }
  };

  useEffect(() => {
    api.moodOptions().then((o) => {
      moodCheckedAt.current = Date.now(); // a reload starts the 2-hour check-in clock fresh
      setMoodMode(o.current);
    }).catch(() => {});
  }, []);

  // 24HR check-in: every 2 hours the DJ asks if you're still feeling it, like a friend on the decks.
  useEffect(() => {
    if (!moodMode?.active) return;
    const id = window.setInterval(() => {
      if (Date.now() - moodCheckedAt.current >= 2 * 60 * 60 * 1000) {
        moodCheckedAt.current = Date.now();
        setMoodPicker((p) => (p === "closed" ? "check-in" : p));
      }
    }, 60_000);
    return () => window.clearInterval(id);
  }, [moodMode?.active]);

  const updateAlbumMode = async (mode?: "purist" | "party", crossfadeS?: number) => {
    try {
      const st = await api.setAlbumMode({ mode, crossfade_s: crossfadeS });
      setAlbum(st);
      auto.setAlbum(st);
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const stopAlbumMode = async () => {
    try {
      const st = await api.stopAlbum();
      setAlbum(st);
      auto.setAlbum(st);
      notify("Exited album mode - back to live DJ mixing");
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const toggleLike = async (trackId: number) => {
    try {
      const t = await api.toggleLike(trackId);
      setTracks((prev) => prev.map((x) => (x.id === trackId ? { ...x, liked: t.liked } : x)));
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const pushQueue = async (trackId: number, position: "next" | "end") => {
    try {
      const st = await api.pushQueue(trackId, position);
      setOrder(st);
      notify(position === "next" ? "Queued to play next" : "Added to end of queue");
      if (autoState.enabled) void auto.replan();
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const startDaylistSession = async (presetId: string) => {
    try {
      const r = await api.startSession(presetId);
      setTuner(r.tuner);
      notify(r.message);
      if (autoState.enabled) void auto.replan();
      else await auto.enable();
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const changeTuner = async (nextTuner: QueueTuner) => {
    setTuner(nextTuner);
    try {
      await api.setTuner(nextTuner);
      if (autoState.enabled) void auto.replan();
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const changePersona = async (nextPersona: DJPersona) => {
    setPersona(nextPersona);
    try {
      await api.setPersona(nextPersona);
    } catch (e) {
      notify((e as Error).message);
    }
  };

  const clearChat = async () => {
    setChatMessages([]);
    await api.clearChat().catch(() => undefined);
  };

  const saveName = async (name: string) => {
    await engine.resume();
    const p = await api.setProfile(name);
    setListener(p.name);
    setAskName(false);
    void auto.say(p.reply);
  };

  const toggleRec = async () => {
    await engine.resume();
    if (recorder.recording) {
      const made = await api.tape(recorder.startedAt / 1000, Date.now() / 1000).catch(() => null);
      const blob = await recorder.stop(made);
      setRec({ on: false, s: 0, bytes: 0 });
      if (made?.mixes.length) {
        setTape(made);
        notify(`Saved with ${made.mixes.length} mixes. Liked it? Press TEACH and I'll mix like that`);
      }
      if (blob) {
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = `nqdj-mix-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-")}.wav`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
      }
    } else {
      await recorder.start();
      setRec({ on: true, s: 0, bytes: 0 });
    }
  };

  const liveDeck = autoState.live ? decks[autoState.live] : a.playing ? decks.A : b.playing ? decks.B : null;
  const liveTrack = liveDeck?.track ?? null;
  const masterBpm = liveDeck?.bpm ?? 0;
  const plan = autoState.plan;
  const liveId = autoState.live;

  useEffect(() => {
    if (!autoState.enabled || autoState.album?.active || !liveTrack?.id) {
      setChoices([]);
      return;
    }
    void api.nextChoices({ current_id: liveTrack.id, history: autoState.history })
      .then(setChoices)
      .catch(() => undefined);
  }, [autoState.enabled, autoState.album?.active, liveTrack?.id, autoState.history, tuner]);

  const mood: MascotMood =
    listening ? "listening"
      : talking ? "talking"
      : hypeFlash ? "hype"
      : autoState.status === "mixing" ? "mixing"
      : autoState.status === "choosing" || autoState.status === "loading" ? "thinking"
      : a.playing || b.playing ? "idle" : "sleep";

  // Window / taskbar title follows the music.
  const titleText = liveTrack ? `${liveTrack.artist ? `${liveTrack.artist} - ` : ""}${liveTrack.title} · NQ DJ` : "NQ DJ";
  useEffect(() => {
    document.title = titleText;
  }, [titleText]);

  // The deck a listener last played by hand, so a paused manual deck keeps its place on the lock screen.
  const [lastDeck, setLastDeck] = useState<DeckId>("A");
  useEffect(() => {
    if (a.playing && !b.playing) setLastDeck("A");
    else if (b.playing && !a.playing) setLastDeck("B");
  }, [a.playing, b.playing]);
  const mediaTrack = liveTrack ?? decks[lastDeck].track ?? null;

  // Lock screen / media keys show the live track; play, pause and next work from headphones too.
  useMediaSession(mediaTrack, a.playing || b.playing, {
    play: () => {
      void engine.resume();
      auto.resumeAll(lastDeck);
    },
    pause: () => auto.pauseAll(),
    next: () => void auto.mixNow(),
  });
  // A long AUTO set should not stop because the laptop went to sleep.
  useWakeLock(autoState.enabled && (a.playing || b.playing));

  return (
    <div className="app" ref={appRef} onPointerDown={() => void engine.resume().then(() => lock.start()).catch(() => undefined)}>
      <TopBar
        auto={autoState.enabled} onAuto={toggleAuto}
        vibe={autoState.vibe} phase={phase} onVibe={(v) => void auto.setVibe(v)}
        voice={autoState.voiceOn} onVoice={() => auto.setVoice(!autoState.voiceOn)}
        masterBpm={masterBpm} jevOnline={!!health?.jev_online} wsUp={wsUp}
        recording={rec.on} recSeconds={rec.s} recBytes={rec.bytes} onRecord={toggleRec}
        tapeMixes={tape?.mixes.length ?? 0} onTeach={() => void learnTape(tape)}
        onTeachFile={(f) => void readTape(f).then(learnTape)}
        sampleRate={engine.ctx.sampleRate}
        mixStyle={autoState.mixStyle} onMixStyle={(m) => void auto.setMixStyle(m)}
        autoMatch={autoMatch} onAutoMatch={() => setAutoMatch((v) => !v)}
        flair={autoState.flair} onFlair={(f) => void auto.setFlair(f)}
        volume={volume} onVolume={setVolume} onHelp={() => setHelp(true)}
        fm={autoState.fm} onFm={() => auto.setFm(!autoState.fm)}
        sound={sound} onSound={setSound}
        album={album}
        boothMode={boothMode} onBoothMode={setBoothMode}
        moodMode={moodMode} onMood={() => setMoodPicker("ask")}
      />

      {boothMode === "video" && (
        <VideoStage
          decks={decks}
          engine={engine}
          auto={autoState}
          crossfader={crossfader}
          videoReadyTick={videoReadyTick}
          dj={
            <Mascot mood={mood} bpm={masterBpm} line={null} crossfader={autoState.live === "B" ? 1 : autoState.live === "A" ? 0 : crossfader}
              analyser={engine.analyser} onAir={autoState.fm} name={listener} momentum={momentum} barsToMix={autoState.barsToMix} genre={liveTrack?.genre} />
          }
          onError={notify}
        />
      )}

      {boothMode === "dj" && (
      <div className="decks">
        <DeckView
          deck={decks.A} other={decks.B} color={AMBER} live={liveId === "A"}
          mixOut={liveId === "A" ? plan?.mix_out_s ?? null : null}
          mixIn={liveId === "B" ? plan?.mix_in_s ?? null : null}
          onDropTrack={(d, id) => void loadToDeck(d, id)}
          autoMatch={autoMatch}
        />
        <Mascot mood={mood} bpm={masterBpm} line={autoState.lastVoice?.text ?? null} crossfader={autoState.live === "B" ? 1 : autoState.live === "A" ? 0 : crossfader}
          analyser={engine.analyser} onAir={autoState.fm} name={listener} momentum={momentum} barsToMix={autoState.barsToMix} genre={liveTrack?.genre} />
        <DeckView
          deck={decks.B} other={decks.A} color={CYAN} live={liveId === "B"}
          mixOut={liveId === "B" ? plan?.mix_out_s ?? null : null}
          mixIn={liveId === "A" ? plan?.mix_in_s ?? null : null}
          onDropTrack={(d, id) => void loadToDeck(d, id)}
          autoMatch={autoMatch}
        />
      </div>
      )}

      <Mixer
        a={decks.A} b={decks.B} crossfader={crossfader} onCrossfader={setCrossfader}
        level={() => engine.level()} mixProgress={autoState.mixProgress}
        lock={lock.store}
        soundboard={soundboard}
        canManualMix={!autoState.enabled && !autoState.manualMix && a.playing !== b.playing && !!a.track && !!b.track}
        canFadeOut={a.playing || b.playing}
        onManualMix={(s) => {
          if (s === "fade_out") {
            auto.smartFadeOutActive(4);
            return;
          }
          if (s === "smart_fade") {
            void auto.smartFadeNow();
            return;
          }
          void auto.manualMix(s).then((used) => {
            if (used && s === "auto") notify(`NQ DJ picked ${used.replace("_", " ").toUpperCase()} for this mix`);
          });
        }}
      />

      <Splitter
        axis="y" cssVar="--bottom-h" storageKey="nqdj.bottomH" target={() => appRef.current}
        compute={(e, el) => el.getBoundingClientRect().bottom - e.clientY - 4}
        min={120} max={() => window.innerHeight - 200}
      />

      <div className="bottom" ref={bottomRef}>
        <Library
          tracks={tracks}
          playingIds={[a.track?.id, b.track?.id].filter((x): x is number => !!x)}
          refCamelot={liveTrack?.camelot ?? null}
          refBpm={liveDeck?.bpm || null}
          scan={scan}
          musicDir={health?.music_dir ?? ""}
          onScan={(force) => api.scan(force).catch((e) => notify(e.message))}
          onLoad={loadIdle}
          onMixIn={mixIn}
          onSampleSong={(id) => void soundboard.sampleSong(id, "user")}
          onAddFiles={(f) => void addFiles(f)}
          onOpenFolder={() => void api.openFolder().catch((e) => notify(e.message))}
          upload={upload}
          broken={broken}
          sourceStatus={sourceStatus}
          onError={notify}
          onTab={(t) => void onLibraryTab(t)}
          onStation={(q, g, src) => void setStation(q, g, src)}
          order={order}
          onOrder={(on, s, pin) => void setSmartOrder(on, s, pin)}
          onReorderQueue={(ids) => void reorderOrderQueue(ids)}
          album={album}
          onStartLocalAlbum={(alb, m, idx, xf) => void startLocalAlbum(alb, m, idx, xf)}
          onStartOnlineAlbum={(url, title, artist, m, xf) => void startOnlineAlbum(url, title, artist, m, xf)}
          onAutoMixCollection={(url, title, artist, kind, idx) => void startCollectionMix(url, title, artist, kind, idx)}
          onStartForYouMix={() => void startForYouMix()}
          onSetAlbumMode={(m, xf) => void updateAlbumMode(m, xf)}
          onStopAlbum={() => void stopAlbumMode()}
          onToggleLike={(id) => void toggleLike(id)}
          onPushQueue={(id, pos) => void pushQueue(id, pos)}
          onStartSession={(id) => void startDaylistSession(id)}
        />
        <Splitter
          axis="x" cssVar="--lib-w" storageKey="nqdj.libW" target={() => bottomRef.current}
          compute={(e, el) => e.clientX - el.getBoundingClientRect().left - 3}
          min={320} max={() => (bottomRef.current?.getBoundingClientRect().width ?? 1200) - 300}
        />
        <AIPanel
          auto={autoState} decisions={decisions} soundboard={soundboard}
          onVeto={() => void auto.veto("veto")}
          onPickAnother={() => void auto.veto("pick_another")}
          onMixNow={() => void auto.mixNow()}
          onSwitch={() => void auto.switchItUp()}
          radio={radio}
          onRate={(v) => void auto.rate(v)}
          onRateMove={(v) => void auto.rateMove(v)}
          playedTick={playedTick}
          onCommand={runCommand} canTranscribe={!!health?.voice?.stt} listener={listener}
          onRename={() => setAskName(true)}
          onListening={(on) => { setListening(on); if (on) engine.duckOn(); else engine.duckOff(); }}
          tuner={tuner} onTuner={(t) => void changeTuner(t)}
          persona={persona} onPersona={(p) => void changePersona(p)}
          chatMessages={chatMessages} onClearChat={() => void clearChat()}
          momentum={momentum}
          choices={choices}
          onPickChoice={(id) => void pickChoice(id)}
          onHypeTap={() => void triggerHypeTap()}
          onReload={triggerReload}
          onRoulette={() => void triggerRoulette()}
          rouletteSpinning={rouletteSpinning}
        />
      </div>
      {help && <HelpOverlay onClose={() => setHelp(false)} />}
      {moodPicker !== "closed" && (
        <MoodPicker
          current={moodMode} checkIn={moodPicker === "check-in"}
          onStart={startMood} onStop={() => void stopMood()}
          onClose={() => { moodCheckedAt.current = Date.now(); setMoodPicker("closed"); }}
        />
      )}
      {askName && <NameModal current={listener} onSave={saveName} onClose={() => setAskName(false)} />}
      <div className="toast-live" role="status" aria-live="polite">{toast && <div className="toast">{toast}</div>}</div>
    </div>
  );
}
