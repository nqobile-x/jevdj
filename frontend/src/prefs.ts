import { SOUND_PROFILES, type SoundProfile } from "./audio/engine";

/** Per-machine UI preferences, kept in localStorage so the booth comes back the way you left it. */

export interface Prefs {
  voice: boolean; // DJ voice lines on/off
  autoMatch: boolean; // MATCH: loaded tracks sync tempo and start on the beat
  volume: number; // speaker volume 0..1 (does not affect recordings)
  fm: boolean; // NQ FM radio mode
  sound: SoundProfile; // output tuning for this device
}

const KEY = "nqdj.prefs";
const DEFAULTS: Prefs = { voice: true, autoMatch: true, volume: 1, fm: false, sound: "flat" };

export function loadPrefs(): Prefs {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Prefs>;
    const volume = typeof raw.volume === "number" && Number.isFinite(raw.volume) ? Math.min(1, Math.max(0, raw.volume)) : DEFAULTS.volume;
    return {
      voice: typeof raw.voice === "boolean" ? raw.voice : DEFAULTS.voice,
      autoMatch: typeof raw.autoMatch === "boolean" ? raw.autoMatch : DEFAULTS.autoMatch,
      volume,
      fm: typeof raw.fm === "boolean" ? raw.fm : DEFAULTS.fm,
      sound: SOUND_PROFILES.some((s) => s.id === raw.sound) ? (raw.sound as SoundProfile) : DEFAULTS.sound,
    };
  } catch {
    return { ...DEFAULTS }; // storage blocked or corrupt: run with defaults
  }
}

export function savePrefs(p: Prefs): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(p));
  } catch {
    /* storage unavailable: preferences just don't persist */
  }
}
