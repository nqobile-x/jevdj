export type Vibe = "auto" | "warm-up" | "build" | "peak" | "cool-down";
export type Phase = Exclude<Vibe, "auto">;
export type TransitionStyle =
  | "long_blend" | "quick_cut" | "filter_fade" | "echo_out" | "wash_out" | "brake" | "loop_roll"
  | "chop" | "tease" | "rewind" | "log_drum_swap" | "word_play" | "double_drop" | "siren_spin" | "stem_mashup"
  | "smart_fade" | "smart_transition";
export type MixStyle = "auto" | "radio" | "club" | "quick" | "sample";
export type Flair = "auto" | "smooth" | "creative" | "turnt";
export type DeckId = "A" | "B";

export type TrackSource = "audius" | "youtube" | "tiktok";

export interface TrackSummary {
  id: number;
  path: string;
  title: string;
  artist: string;
  genre: string;
  duration: number;
  bpm: number;
  beat_period: number;
  first_beat: number;
  first_downbeat: number;
  key_name: string;
  camelot: string;
  key_confidence: number;
  energy: number;
  intro_end: number;
  outro_start: number;
  source?: TrackSource | null;
  permalink?: string | null;
}

export interface TrackDetail extends TrackSummary {
  energy_bars: number[];
  vocal_bars: number[];
  downbeats: number[];
}

export interface NextResponse {
  track: TrackSummary;
  source: "jev" | "rules" | "order";
  confidence: number | null;
  reason: string;
  fallback: string | null;
  decision_ids: number[];
  phase: Phase;
  candidates: number;
}

export interface TransitionPlan {
  style: TransitionStyle;
  bars: number;
  mix_out_s: number;
  mix_in_s: number;
  rate: number;
  out_bar: number;
  shifted_for_vocals: boolean;
  notes: string[];
  source: "jev" | "rules";
  confidence: number | null;
  fallback: string | null;
  tempo_ramp?: { out_rate: number; bars: number } | null;
  loop?: { start_s: number; end_s: number; bars: number } | null;
  pre?: { type: "run_it_back"; bar: number; jump_to_s: number; bars: number } | null;
  edit?: { at_s: number; to_s: number; from_bar: number; to_bar: number } | null;
}

export interface LearnedStyle {
  up: number;
  down: number;
  n: number;
  bonus: number;
}

export type SamplerMode = "auto" | "shot" | "loop" | "stutter" | "chop";

export interface SamplerBankItem {
  track_id: number;
  title: string;
  artist: string;
  genre: string;
  bpm: number;
  camelot: string;
  best_pad: string;
  best_mode: SamplerMode;
  slice_s: number;
  score: number;
}

export interface SongSamplePick {
  track_id: number;
  title: string;
  artist: string;
  bpm: number;
  camelot: string;
  best_pad: string;
  best_mode: SamplerMode;
  slice_s: number;
  hook_in_s: number;
  hook_out_s: number;
  dur_s: number;
  score: number;
}

export interface CrateProfile {
  total_tracks: number;
  local_tracks: number;
  youtube_tracks: number;
  audius_tracks: number;
  bpm_clusters: { band: string; count: number }[];
  top_keys: { camelot: string; count: number }[];
  genres: { genre: string; count: number }[];
  vocal_led_pct: number;
  smooth_pair_pct: number;
  top_pairs: {
    from: string;
    to: string;
    bpm: string;
    camelot: string;
    style: string;
    smoothness: number;
    score: number;
  }[];
  summary: string;
  sampler_bank?: SamplerBankItem[];
  trained_sampler?: Record<string, LearnedStyle>;
}

export interface Decision {
  id: number;
  ts: number;
  kind: string;
  source: "jev" | "rules" | "user" | "groq" | "template" | "order";
  question: string | null;
  options: unknown;
  answer: unknown;
  confidence: number | null;
  probabilities: Record<string, number> | null;
  reason: string | null;
}

export interface Health {
  ok: boolean;
  jev_online: boolean;
  voice: { groq: boolean; kokoro: boolean; stt?: boolean; groq_tts?: boolean; groq_tts_retry_s?: number };
  music_dir: string;
  music_dir_exists: boolean;
  tracks: number;
  set_id: number | null;
  phase: Phase;
  vibe: Vibe;
  mix_style?: MixStyle;
  flair?: Flair;
  app?: string;
  listener?: string;
  needs_name?: boolean;
}

/** One played track in the set history (title etc. are null once a track has been removed). */
export interface HistoryRow {
  id: number;
  track_id: number;
  started_at: number;
  transition: string | null;
  source: string | null;
  phase: string | null;
  title: string | null;
  artist: string | null;
  bpm: number | null;
  camelot: string | null;
}

export type ServerEvent =
  | { type: "hello"; jev_online: boolean; phase: Phase; vibe: Vibe }
  | { type: "decision"; decision: Decision }
  | { type: "scan_started"; total: number; cached: number; root: string }
  | { type: "scan_progress"; done: number; total: number; current: string; error: string | null }
  | { type: "scan_finished"; analysed?: number; failed?: number; removed?: number; total_files?: number; error?: string; quiet?: boolean }
  | { type: "phase"; phase: Phase; vibe: Vibe; source: string }
  | { type: "set_started"; set_id: number; vibe: Vibe; phase: Phase }
  | { type: "played"; track_id: number; played: number }
  | { type: "profile"; name: string }
  | { type: "library_change"; added: string[]; removed: number; changed: number }
  | { type: "scan_reason"; reason: string }
  | { type: "mix_style"; mix_style: MixStyle }
  | { type: "flair"; flair: Flair }
  | { type: "source_progress"; source: string; id: string; stage: string; title?: string; track_id?: number; error?: string }
  | ({ type: "radio" } & RadioStatus)
  | ({ type: "order" } & OrderStatus);

export type OrderShape = "auto" | "journey" | "build" | "peak" | "wave" | "chill";

export interface OrderItem {
  id: number;
  pos: number;
  energy: number;
  played: boolean;
  smooth: 0 | 1 | 2 | 3 | null; // how smooth the mix INTO this track is
  target_energy?: number;
  phase?: Phase;
  key_dist?: number | null;
  bpm_delta?: number | null;
}

export interface OrderStatus {
  active: boolean;
  shape: OrderShape;
  resolved_shape?: Exclude<OrderShape, "auto">;
  scope: "library" | "audius" | "stream";
  total: number;
  smooth_pct: number | null;
  harmonic_pct?: number | null;
  duration_s?: number;
  items: OrderItem[];
}

export interface RadioStatus {
  active: boolean;
  source?: "audius" | "stream";
  query: string | null;
  genre: string | null;
  ready: number;
  total: number;
  adding: number;
}

export interface VoiceLine {
  text: string;
  source: string;
  audio_url: string | null;
  /** No natural voice available right now: show the line, do not read it in a robot voice. */
  silent?: boolean;
}
