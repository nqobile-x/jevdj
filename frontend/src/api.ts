import type {
  AdlibClip, PadClip, AlbumGroup, AlbumSessionStatus, BoothMomentum, ChatMessage, CrateProfile, Decision, DJPersona, EvolutionStatus, Flair, GenreMasteryReport, Health, Mashup, MixCraftReport, HistoryRow, LearnedStyle, MixStyle, MoodOption, MoodOptions, MoodStartResult, MoodStatus, NextChoiceCard, NextResponse, OnlineCollection, OrderShape, OrderStatus, ProactiveReply, QueueTuner, RadioStatus, RouletteResult, SamplerBankItem, SamplerMode, ServerEvent, SessionPreset, SongSamplePick, TasteDNA, TasteSuggestions, TrackDetail, TrackSummary, TransitionPlan, Vibe, VideoStatus, VoiceLine,
} from "./types";

import type { MixTape } from "./audio/recorder";

export const API = "/api";

/** What NQ DJ understood from a typed / spoken request, and its answer. */
export interface CommandResult {
  action: string;
  query?: string;
  /** Resolves when the DJ has finished saying the answer. */
  spoken?: Promise<void>;
  heard: string;
  reply: VoiceLine;
  track_id?: number;
  title?: string;
  vibe?: Vibe;
  delta?: number;
  level?: number;
  name?: string;
  shape?: OrderShape;
  active?: boolean;
  mode?: SamplerMode;
  mix_style?: MixStyle;
  genre?: string;
  steer?: SteerState;
  chips?: string[];
  tuner?: QueueTuner;
  persona?: DJPersona;
  album?: AlbumSessionStatus;
  mood?: MoodOption;
  mood_source?: "stream" | "library";
  first_track_id?: number | null;
  radio?: RadioStatus;
  order?: OrderStatus;
}

/** The DJ may answer a skip on its own: two skips of one genre and it moves on, and says so. */
export interface OverrideResult {
  id: number;
  decision_id: number;
  steer?: SteerState;
  say?: string;
}

export interface SetRecap {
  tracks: number;
  minutes: number;
  genres: string[];
  text: string;
}

export interface SteerState {
  focus: string | null;
  avoid: string[];
  mood: "dark" | "bright" | null;
  tempo: "up" | "down" | null;
  summary: string;
  active: boolean;
}

export interface AudiusTrack {
  id: string;
  title: string;
  artist: string;
  genre: string;
  duration: number;
  bpm: number | null;
  key: string | null;
  camelot: string | null;
  energy: number | null; // NQ DJ's measurement: only once the track is added
  plays: number;
  artwork: string | null;
  permalink: string | null;
  added: boolean;
  adding: boolean;
  track_id: number | null;
  platform?: "youtube" | "tiktok";
}

async function req<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {};
  const res = await fetch(API + path, {
    ...rest,
    headers: json !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not json */
    }
    throw new Error(`${res.status} ${detail}`);
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, json: unknown = {}) => req<T>(path, { method: "POST", json });

export const api = {
  health: () => req<Health>("/health"),
  library: () => req<TrackSummary[]>("/library"),
  track: (id: number) => req<TrackDetail>(`/library/${id}`),
  deleteTrack: (trackId: number) => req<{ ok: boolean; deleted_id: number; count: number }>(`/library/${trackId}`, { method: "DELETE" }),
  scan: (force = false) => post<{ started: boolean; files: number }>("/library/scan", { force }),
  /** Another song's voice over this one, landing between two bars. Poll mashupStatus until it is ready. */
  mashupPrepare: (id: number, after: number, before: number, avoid: number) => post<Mashup>(`/mashup/${id}/prepare?after=${after}&before=${before}&avoid=${avoid}`),
  mashupStatus: (id: number) => req<Mashup>(`/mashup/${id}`),
  padKit: () => req<{ fl: boolean; pads: Record<string, PadClip[]> }>("/pads"),
  adlibsPrepare: (id: number) => post<{ status: "preparing" | "ready" | "none"; clips: AdlibClip[] }>(`/adlibs/${id}/prepare`),
  adlibsStatus: (id: number) => req<{ status: "preparing" | "ready" | "none"; clips: AdlibClip[] }>(`/adlibs/${id}`),
  audioUrl: (id: number) => `${API}/audio/${id}`,
  startSet: (vibe: Vibe) => post<{ set_id: number; vibe: Vibe }>("/set/start", { vibe }),
  setVibe: (vibe: Vibe) => post("/set/vibe", { vibe }),
  next: (body: { current_id: number | null; history: number[]; vibe: Vibe; exclude?: number[]; switch?: boolean }) =>
    post<NextResponse>("/brain/next", body),
  transition: (from_id: number, to_id: number, start_s: number | null = null) =>
    post<TransitionPlan>("/brain/transition", { from_id, to_id, start_s }),
  setMixStyle: (mix_style: MixStyle) => post("/set/mix-style", { mix_style }),
  grid: (id: number, shift_s: number, source: "user" | "beatlock") =>
    post<TrackDetail>(`/library/${id}/grid`, { shift_s, source }),
  saveHotCues: (id: number, hot_cues: (number | null)[]) =>
    post<TrackDetail>(`/library/${id}/cues`, { hot_cues }),
  openFolder: () => post<{ opened: string }>("/library/open-folder"),
  libraryErrors: () => req<TrackSummary[]>("/library?errors=true").then((l) => l.filter((t) => (t as TrackSummary & { error?: string }).error)),
  /** Upload files into MUSIC_DIR with progress (0..1). */
  upload: (files: File[], onProgress: (p: number) => void) =>
    new Promise<{ saved: string[]; rejected: { file: string; reason: string }[] }>((resolve, reject) => {
      const form = new FormData();
      files.forEach((f) => form.append("files", f, f.name));
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${API}/library/upload`);
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      xhr.onload = () => (xhr.status < 300 ? resolve(JSON.parse(xhr.responseText)) : reject(new Error(`${xhr.status} ${xhr.responseText}`)));
      xhr.onerror = () => reject(new Error("upload failed"));
      xhr.send(form);
    }),
  override: (action: string, track_id: number | null, note?: string) =>
    post<OverrideResult>("/brain/override", { action, track_id, note }),
  recap: () => req<SetRecap>("/set/recap"),
  /** prev: how long the track that was on air really played, and which track that was. */
  played: (track_id: number, transition: string | null, source: string | null,
    prev: { track_id: number; played_s: number } | null = null) =>
    post("/history/played", {
      track_id, transition, source,
      ...(prev ? { prev_played_s: prev.played_s, prev_track_id: prev.track_id } : {}),
    }),
  decisions: (limit = 80) => req<Decision[]>(`/decisions?limit=${limit}`),
  voiceLine: (current_id: number | null, next_id: number, mode: "intro" | "next" | "switch" | "ident" | "album_intro" | "album_mid" | "album_outro" = "next") =>
    post<VoiceLine>("/voice/line", { current_id, next_id, mode }),
  history: () => req<HistoryRow[]>("/history"),
  profile: () => req<{ name: string; needs_name: boolean }>("/profile"),
  setProfile: (name: string) => post<{ name: string; needs_name: boolean; reply: VoiceLine }>("/profile", { name }),
  /** speak=false: the answer text comes back at once; fetch its audio with say() while the action runs. */
  command: (text: string, current_id: number | null, speak = false, next_id: number | null = null) =>
    post<CommandResult>("/voice/command", { text, current_id, speak, next_id }),
  say: (text: string) => post<VoiceLine>("/voice/say", { text }),
  transcribe: (audio: Blob) => {
    const form = new FormData();
    form.append("file", audio, audio.type.includes("ogg") ? "speech.ogg" : audio.type.includes("mp4") ? "speech.mp4" : "speech.webm");
    return req<{ text: string }>("/voice/transcribe", { method: "POST", body: form });
  },
  exportUrl: (format: "json" | "txt") => `${API}/history/export?format=${format}`,
  audiusSearch: (q: string) => req<AudiusTrack[]>(`/sources/audius/search?q=${encodeURIComponent(q)}&limit=40`),
  audiusTrending: (genre: string) => req<AudiusTrack[]>(`/sources/audius/trending?genre=${encodeURIComponent(genre)}&limit=40`),
  audiusAdd: (id: string) => post<{ queued: boolean }>("/sources/audius/add", { id }),
  streamSearch: (q: string) => req<AudiusTrack[]>(`/sources/stream/search?q=${encodeURIComponent(q)}&limit=25`),
  streamAdd: (id: string, url?: string | null) => post<{ queued: boolean; id: string; track_id?: number }>("/sources/stream/add", { id, url }),
  radioStart: (query: string | null, genre: string | null = null, source: "audius" | "stream" = "audius") =>
    post<RadioStatus>("/radio/start", { query, genre, source }),
  radioStop: () => post<RadioStatus>("/radio/stop"),
  setFlair: (flair: Flair) => post("/set/flair", { flair }),
  order: () => req<OrderStatus>("/set/order"),
  setOrder: (active: boolean, shape: OrderShape | null, current_id: number | null, pin_next_id: number | null = null) =>
    post<OrderStatus>("/set/order", { active, shape, current_id, pin_next_id }),
  setOrderQueue: (ids: number[]) => post<OrderStatus>("/set/order/queue", { ids }),
  feedback: (value: 1 | -1, style: string, note?: string) =>
    post<{ learned: Record<string, LearnedStyle> }>("/feedback", { kind: "transition", value, style, note }),
  samplerFeedback: (value: 1 | -1, style: string, note?: string) =>
    post<{ learned: Record<string, LearnedStyle>; sampler: Record<string, LearnedStyle> }>("/feedback", {
      kind: "sampler",
      value,
      style,
      note,
    }),
  learning: () =>
    req<{ styles: Record<string, LearnedStyle>; sampler?: Record<string, LearnedStyle>; profile?: CrateProfile }>("/learning"),
  trainBrain: () =>
    post<{ ok: boolean; profile: CrateProfile; styles: Record<string, LearnedStyle>; sampler?: Record<string, LearnedStyle> }>("/brain/train"),
  trainSampler: () =>
    post<{ ok: boolean; sampler: Record<string, LearnedStyle>; bank: SamplerBankItem[]; profile: CrateProfile }>("/sampler/train"),
  samplerStatus: () =>
    req<{ sampler: Record<string, LearnedStyle>; bank: SamplerBankItem[] }>("/sampler/status"),
  samplerPick: (body: { current_id?: number | null; track_id?: number | null; mode?: SamplerMode | null } = {}) =>
    post<SongSamplePick>("/sampler/pick", body),
  resetLearning: () => post("/learning/reset"),
  evolution: () => req<EvolutionStatus>("/brain/evolution"),
  resetEvolution: () => post<EvolutionStatus>("/brain/evolution/reset"),
  alternatives: (from_id: number, to_id: number, start_s: number | null, exclude: string[]) =>
    post<TransitionPlan[]>("/brain/alternatives", { from_id, to_id, start_s, exclude }),
  prelistenLog: (body: { score: number; style: string; issues: string[]; fixes: string[]; beat_error_ms: number | null;
    switched_from?: string | null; render_ms?: number; from_id?: number | null; to_id?: number | null; key_consonance?: number | null }) =>
    post("/brain/prelisten", body),
  soundboardLog: (
    pad: string,
    label: string,
    source: "user" | "jev",
    reason: string,
    mode: SamplerMode = "auto",
    track_id: number | null = null,
    slice_s: number | null = null,
  ) => post<{ decision_id: number }>("/brain/soundboard", { pad, label, source, reason, mode, track_id, slice_s }),
  albums: () => req<AlbumGroup[]>("/albums"),
  searchOnlineAlbums: (q: string) => req<OnlineCollection[]>(`/sources/albums/search?q=${encodeURIComponent(q)}&limit=10`),
  searchOnlinePlaylists: (q: string) => req<OnlineCollection[]>(`/sources/playlists/search?q=${encodeURIComponent(q)}&limit=12`),
  resolveStreamCollection: (url: string) => req<OnlineCollection>(`/sources/stream/collection?url=${encodeURIComponent(url)}`),
  startCollectionMix: (body: { url: string; title?: string; artist?: string; kind?: "album" | "playlist"; auto_order?: boolean; shape?: OrderShape; start_index?: number }) =>
    post<{ radio: RadioStatus; first_track_id: number | null; title: string; artist: string; kind: string; track_count: number; order: OrderStatus }>("/radio/collection", body),
  /** "Play some John Legend": a station of that artist, new music included. */
  requestStation: (query: string) =>
    post<{ radio: RadioStatus; first_track_id: number | null; order: OrderStatus; label: string; related: string[] }>("/radio/request", { query }),
  /** Open the session on new music from the lanes this listener likes. */
  startFresh: () =>
    post<{ radio: RadioStatus; first_track_id: number | null; order: OrderStatus; seeds: string[] }>("/radio/fresh"),
  tape: (since: number, until: number) => req<MixTape>(`/set/tape?since=${since}&until=${until}`),
  learnTape: (tape: MixTape) => post<{ mixes: number; styles: string[]; already: boolean }>("/brain/learn-tape", tape),
  startForYouMix: () =>
    post<{ radio: RadioStatus; first_track_id: number | null; seeds: string[]; label: string; order: OrderStatus }>("/radio/for-you"),
  moodOptions: () => req<MoodOptions>("/mood/options"),
  startMood: (body: { mood?: string; text?: string; source?: "auto" | "stream" | "library"; genre?: string }) =>
    post<MoodStartResult>("/mood/start", body),
  stopMood: () => post<MoodStatus>("/mood/stop"),
  tasteSuggestions: () => req<TasteSuggestions>("/taste/suggestions"),
  albumStatus: () => req<AlbumSessionStatus>("/album"),
  startAlbum: (body: { track_ids?: number[]; album_url?: string; title?: string; artist?: string; mode?: "purist" | "party"; crossfade_s?: number; start_index?: number }) =>
    post<AlbumSessionStatus>("/album/start", body),
  setAlbumMode: (body: { mode?: "purist" | "party"; crossfade_s?: number }) => post<AlbumSessionStatus>("/album/mode", body),
  stopAlbum: () => post<AlbumSessionStatus>("/album/stop"),
  toggleLike: (trackId: number) => post<TrackSummary>(`/library/${trackId}/like`),
  tasteDna: () => req<TasteDNA>("/taste/dna"),
  setTuner: (tuner: QueueTuner) => post<{ tuner: QueueTuner }>("/set/tuner", { tuner }),
  setPersona: (persona: DJPersona) => post<{ persona: DJPersona }>("/set/persona", { persona }),
  sessionPresets: () => req<SessionPreset[]>("/sessions/presets"),
  startSession: (preset_id: string) => post<{ preset: SessionPreset; vibe: Vibe; tuner: QueueTuner; steer: SteerState; message: string }>("/sessions/start", { preset_id }),
  pushQueue: (track_id: number, position: "next" | "end") => post<OrderStatus>("/set/queue/push", { track_id, position }),
  chatHistory: (limit = 40) => req<ChatMessage[]>(`/voice/chat?limit=${limit}`),
  clearChat: () => req<{ ok: boolean }>("/voice/chat", { method: "DELETE" }),
  checkProactive: (body: { current_id: number | null; previous_id?: number | null; speak?: boolean }) =>
    post<ProactiveReply>("/brain/proactive", body),
  nextChoices: (body: { current_id: number | null; history: number[]; exclude?: number[] }) =>
    post<NextChoiceCard[]>("/brain/choices", body),
  boothMomentum: () => req<BoothMomentum>("/booth/momentum"),
  boothEvent: (body: { kind: string; score?: number; style?: string; detail?: string }) =>
    post<BoothMomentum>("/booth/event", body),
  spinRoulette: () => post<RouletteResult>("/booth/roulette"),
  videoStatus: (id: number, quality = 720) => req<VideoStatus>(`/video/${id}/status?quality=${quality}`),
  prepareVideo: (id: number, quality = 720) => post<VideoStatus>(`/video/${id}/prepare?quality=${quality}`),
  videoUrl: (id: number) => `${API}/video/${id}`,
  brainMastery: () => req<GenreMasteryReport>("/brain/mastery"),
  trainAllGenres: () => post<GenreMasteryReport>("/brain/train-all-genres"),
  mixCraft: () => req<MixCraftReport>("/brain/mix-craft"),
  trainMixing: () => post<MixCraftReport>("/brain/train-mixing"),
};

/** Reconnecting WebSocket for /events. */
export function connectEvents(onEvent: (e: ServerEvent) => void, onStatus: (up: boolean) => void): () => void {
  let ws: WebSocket | null = null;
  let closed = false;
  let retry = 500;
  const open = () => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}${API}/events`);
    ws.onopen = () => {
      retry = 500;
      onStatus(true);
    };
    ws.onmessage = (m) => {
      try {
        onEvent(JSON.parse(m.data));
      } catch {
        /* ignore */
      }
    };
    ws.onclose = () => {
      onStatus(false);
      if (!closed) setTimeout(open, (retry = Math.min(retry * 2, 8000)));
    };
  };
  open();
  return () => {
    closed = true;
    ws?.close();
  };
}
