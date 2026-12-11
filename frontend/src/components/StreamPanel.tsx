import { useEffect, useMemo, useRef, useState } from "react";
import { api, type AudiusTrack } from "../api";
import type { OnlineCollection, TasteSuggestions } from "../types";
import type { SourceStatus } from "./AudiusPanel";
import { fmtTime } from "./DeckView";

type StreamSubMode = "tracks" | "albums" | "playlists";

const FALLBACK_CHIPS = [
  "kabza de small amapiano",
  "kelvin momo private school piano",
  "don toliver",
  "drake r&b",
  "south african afro house",
  "3 step afro tech",
  "tyla amapiano",
  "tiktok amapiano viral",
];

interface Props {
  status: SourceStatus;
  onLoad: (trackId: number) => void;
  onMixIn: (trackId: number) => void;
  onError: (msg: string) => void;
  /** Called whenever the track search changes: AUTO mixes from this station while the tab is open. */
  onStation: (query: string | null, genre: string | null, source: "audius" | "stream") => void;
  onAutoMixCollection?: (url: string, title: string, artist: string, kind: "album" | "playlist", startIndex?: number) => void;
  onStartOnlineAlbum?: (url: string, title: string, artist: string, mode: "purist" | "party", crossfadeS?: number) => void;
  onStartForYou?: () => void;
  refCamelot: string | null;
  refBpm: number | null;
}

function camelotDist(a: string, b: string): number {
  let d = Math.abs(parseInt(a) - parseInt(b));
  d = Math.min(d, 12 - d);
  return d + (a.slice(-1) === b.slice(-1) ? 0 : 1);
}

function bpmGap(a: number, b: number): number {
  let best = Infinity;
  for (const mult of [0.5, 1, 2]) {
    const g = Math.abs(a / (b * mult) - 1);
    if (g < best) best = g;
  }
  return best;
}

function harmonicFit(t: AudiusTrack, refCamelot: string | null, refBpm: number | null): { score: number; label: string; cls: string } {
  if (!t.added || !t.bpm || !t.camelot) return { score: t.added ? 0.2 : -1, label: "", cls: "" };
  if (!refCamelot || !refBpm) return { score: 0.5, label: "READY", cls: "fit-ready" };
  const kd = camelotDist(refCamelot, t.camelot);
  const bg = bpmGap(refBpm, t.bpm);
  const keyScore = kd === 0 ? 1 : kd === 1 ? 0.85 : kd === 2 ? 0.45 : 0.1;
  const bpmScore = Math.max(0, 1 - bg / 0.16);
  const score = 0.55 * keyScore + 0.45 * bpmScore;
  if (kd <= 1 && bg <= 0.04) return { score: score + 0.2, label: "PERFECT", cls: "fit-perfect" };
  if (kd <= 1 && bg <= 0.08) return { score: score + 0.1, label: "HARMONIC", cls: "fit-harmonic" };
  if (bg <= 0.08) return { score, label: "BPM SYNC", cls: "fit-sync" };
  return { score, label: "ANALYSED", cls: "fit-ready" };
}

function isUrl(s: string): boolean {
  const t = s.trim();
  return t.startsWith("http://") || t.startsWith("https://");
}

function isCollectionUrl(s: string): boolean {
  const t = s.trim();
  return isUrl(t) && (t.includes("list=") || t.includes("/playlist") || t.includes("/browse/MPRE"));
}

/** Search YouTube Music tracks, albums & playlists or paste any YouTube / TikTok link. */
export function StreamPanel({
  status, onLoad, onMixIn, onError, onStation,
  onAutoMixCollection, onStartOnlineAlbum, onStartForYou,
  refCamelot, refBpm,
}: Props) {
  const [subMode, setSubMode] = useState<StreamSubMode>("tracks");
  const [q, setQ] = useState("kabza de small amapiano");
  const [activeQuery, setActiveQuery] = useState("kabza de small amapiano");
  const [urlInput, setUrlInput] = useState("");
  const [results, setResults] = useState<AudiusTrack[]>([]);
  const [collections, setCollections] = useState<OnlineCollection[]>([]);
  const [selectedCol, setSelectedCol] = useState<OnlineCollection | null>(null);
  const [colLoading, setColLoading] = useState(false);
  const [launchingUrl, setLaunchingUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [addingUrl, setAddingUrl] = useState(false);
  const [smartSort, setSmartSort] = useState(true);
  const [tasteSug, setTasteSug] = useState<TasteSuggestions | null>(null);
  const pendingMixId = useRef<string | null>(null);

  const refreshSuggestions = () => {
    void api.tasteSuggestions().then(setTasteSug).catch(() => undefined);
  };

  const runSearch = async (query: string, mode: StreamSubMode = subMode, station = true) => {
    const clean = query.trim();
    if (!clean) return;
    setActiveQuery(clean);
    if (isCollectionUrl(clean) && mode === "tracks") {
      setAddingUrl(true);
      try {
        onAutoMixCollection?.(clean, "YouTube Playlist", "", "playlist");
      } finally {
        setAddingUrl(false);
      }
      return;
    }
    if (station) setBusy(true);
    setSelectedCol(null);
    try {
      if (mode === "tracks") {
        if (station && !isUrl(clean)) onStation(clean, null, "stream");
        setResults(await api.streamSearch(clean));
      } else if (mode === "albums") {
        setCollections(await api.searchOnlineAlbums(clean));
      } else {
        setCollections(await api.searchOnlinePlaylists(clean));
      }
      if (station) refreshSuggestions();
    } catch (e) {
      if (station) onError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    refreshSuggestions();
    void runSearch("kabza de small amapiano", "tracks", false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const doneCount = Object.values(status).filter((s) => s.stage === "done").length;
  useEffect(() => {
    if (doneCount && subMode === "tracks" && results.length && activeQuery.trim()) {
      void runSearch(activeQuery, "tracks", false);
    }
    if (doneCount && selectedCol?.url) {
      void api.resolveStreamCollection(selectedCol.url).then(setSelectedCol).catch(() => undefined);
    }
    if (pendingMixId.current) {
      const st = status[pendingMixId.current];
      if (st?.stage === "done" && st.track_id) {
        const tid = st.track_id;
        pendingMixId.current = null;
        onMixIn(tid);
      } else if (st?.stage === "error") {
        pendingMixId.current = null;
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doneCount, status]);

  const submitUrl = async (raw: string) => {
    const u = raw.trim();
    if (!u) return;
    if (!isUrl(u)) {
      setQ(u);
      void runSearch(u, subMode);
      return;
    }
    if (isCollectionUrl(u) && onAutoMixCollection) {
      setAddingUrl(true);
      try {
        await onAutoMixCollection(u, "YouTube Playlist", "", "playlist");
        setUrlInput("");
        refreshSuggestions();
      } finally {
        setAddingUrl(false);
      }
      return;
    }
    setAddingUrl(true);
    try {
      const res = await api.streamAdd("", u);
      setUrlInput("");
      refreshSuggestions();
      if (res.track_id) {
        onMixIn(res.track_id);
      } else if (res.id) {
        pendingMixId.current = res.id;
        void runSearch(u, "tracks", false);
      }
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setAddingUrl(false);
    }
  };

  const pullAndMix = async (t: AudiusTrack) => {
    if (t.added && t.track_id) {
      onMixIn(t.track_id);
      return;
    }
    pendingMixId.current = t.id;
    try {
      const res = await api.streamAdd(t.id, t.permalink);
      refreshSuggestions();
      if (res.track_id) {
        pendingMixId.current = null;
        onMixIn(res.track_id);
      }
    } catch (e) {
      pendingMixId.current = null;
      onError((e as Error).message);
    }
  };

  const openCollection = async (c: OnlineCollection) => {
    setSelectedCol(c);
    if (c.tracks && c.tracks.length > 0) return;
    setColLoading(true);
    try {
      const resolved = await api.resolveStreamCollection(c.url);
      setSelectedCol({ ...c, ...resolved, kind: c.kind });
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setColLoading(false);
    }
  };

  const launchAutoMix = async (c: OnlineCollection, startIndex = 0) => {
    if (!onAutoMixCollection || launchingUrl) return;
    setLaunchingUrl(c.url);
    try {
      await onAutoMixCollection(c.url, c.title, c.artist, c.kind, startIndex);
      refreshSuggestions();
    } finally {
      setLaunchingUrl(null);
    }
  };

  const launchAlbumPlay = async (c: OnlineCollection, mode: "purist" | "party") => {
    if (!onStartOnlineAlbum || launchingUrl) return;
    setLaunchingUrl(c.url);
    try {
      await onStartOnlineAlbum(c.url, c.title, c.artist, mode, mode === "party" ? 2 : 0);
      refreshSuggestions();
    } finally {
      setLaunchingUrl(null);
    }
  };

  const chips = useMemo(() => {
    const learned = tasteSug?.queries ?? [];
    const seen = new Set(learned.map((x) => x.toLowerCase()));
    const combined = [
      ...learned.map((text) => ({ text, learned: true })),
      ...FALLBACK_CHIPS.filter((text) => !seen.has(text.toLowerCase())).map((text) => ({ text, learned: false })),
    ];
    return combined.slice(0, 10);
  }, [tasteSug]);

  const sortedResults = useMemo(() => {
    if (!smartSort) return results;
    return [...results].sort((a, b) => {
      const fa = harmonicFit(a, refCamelot, refBpm).score;
      const fb = harmonicFit(b, refCamelot, refBpm).score;
      if (Math.abs(fb - fa) > 0.01) return fb - fa;
      return 0;
    });
  }, [results, smartSort, refCamelot, refBpm]);

  const switchSubMode = (next: StreamSubMode) => {
    setSubMode(next);
    setSelectedCol(null);
    if (q.trim()) {
      void runSearch(q.trim(), next, next !== "tracks");
    }
  };

  return (
    <div className="audius stream-panel">
      <div className="stream-subtabs">
        <div className="stream-mode-pills" role="group" aria-label="YouTube search mode">
          <button type="button" className={`btn tiny ${subMode === "tracks" ? "on" : ""}`} onClick={() => switchSubMode("tracks")}>
            TRACKS
          </button>
          <button type="button" className={`btn tiny ${subMode === "albums" ? "on" : ""}`} onClick={() => switchSubMode("albums")}>
            ALBUMS
          </button>
          <button type="button" className={`btn tiny ${subMode === "playlists" ? "on" : ""}`} onClick={() => switchSubMode("playlists")}>
            PLAYLISTS
          </button>
        </div>
        {onStartForYou && (
          <button
            type="button"
            className="btn tiny for-you-btn"
            onClick={() => onStartForYou()}
            title="Auto-mix a personalized YouTube Music station learned from your searches, likes, and plays"
          >
            FOR YOU AUTO-MIX
          </button>
        )}
        {tasteSug && tasteSug.bpm_zones.length > 0 && (
          <span className="mono dim small" title="Your learned tempo comfort zones">
            TASTE {tasteSug.bpm_zones.slice(0, 2).map((b) => `${Math.round(b)}`).join("/")} BPM
          </span>
        )}
      </div>

      <div className="audius-bar">
        <form onSubmit={(e) => { e.preventDefault(); if (q.trim()) void runSearch(q.trim(), subMode); }}>
          <input
            className="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={
              subMode === "albums"
                ? "search YouTube Music albums: Don Toliver Nitrous, Kaytranada..."
                : subMode === "playlists"
                  ? "search YouTube Music playlists: Amapiano, Afro House, Late Night R&B..."
                  : "search YouTube Music tracks: amapiano, Kelvin Momo, Drake..."
            }
          />
          <button className="btn small" type="submit" disabled={busy || !q.trim()}>
            {busy ? "..." : "SEARCH"}
          </button>
        </form>
        <form
          className="url-form"
          onSubmit={(e) => {
            e.preventDefault();
            void submitUrl(urlInput);
          }}
        >
          <input
            className="search url-input"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder="paste YouTube track, album or playlist URL..."
          />
          <button className="btn small go" type="submit" disabled={addingUrl || !urlInput.trim()}>
            {addingUrl ? "PULLING..." : "+ PULL & MIX"}
          </button>
        </form>
        {subMode === "tracks" && (
          <button
            className={`btn small ${smartSort ? "on" : ""}`}
            onClick={() => setSmartSort((v) => !v)}
            title="Smart Queue: rank analysed tracks by BPM & Camelot key compatibility with the live deck"
          >
            {smartSort ? "● SMART QUEUE" : "SMART QUEUE"}
          </button>
        )}
      </div>

      <div className="chips">
        {chips.map((c) => (
          <button
            key={c.text}
            className={`chip ${c.learned ? "learned" : ""} ${q.toLowerCase() === c.text.toLowerCase() ? "on" : ""}`}
            title={c.learned ? "Learned from your searches & taste" : "Genre starter"}
            onClick={() => {
              setQ(c.text);
              void runSearch(c.text, subMode);
            }}
          >
            {c.text}
          </button>
        ))}
      </div>

      {subMode !== "tracks" ? (
        selectedCol ? (
          <div className="collection-detail">
            <div className="collection-detail-head">
              <button className="btn tiny" onClick={() => setSelectedCol(null)}>BACK</button>
              {selectedCol.artwork && <img className="collection-thumb" src={selectedCol.artwork} alt={selectedCol.title} />}
              <div className="album-detail-title">
                <b className="ellipsis">{selectedCol.title}</b>
                <span className="dim ellipsis">
                  {selectedCol.artist}
                  {selectedCol.year ? ` · ${selectedCol.year}` : ""}
                  {selectedCol.track_count ? ` · ${selectedCol.track_count} tracks` : ""}
                </span>
              </div>
              <button
                className="btn small go"
                disabled={launchingUrl === selectedCol.url}
                onClick={() => void launchAutoMix(selectedCol, 0)}
                title="Pull and harmonically DJ auto-mix this whole collection with SMART ORDER"
              >
                {launchingUrl === selectedCol.url ? "LOADING..." : "AUTO MIX ▶"}
              </button>
              {onStartOnlineAlbum && (
                <button
                  className="btn small"
                  disabled={launchingUrl === selectedCol.url}
                  onClick={() => void launchAlbumPlay(selectedCol, "purist")}
                  title={selectedCol.kind === "album" ? "Play front to back, gapless (Purist)" : "Play tracks in playlist order"}
                >
                  {selectedCol.kind === "album" ? "PURIST" : "IN ORDER"}
                </button>
              )}
              {selectedCol.kind === "album" && onStartOnlineAlbum && (
                <button
                  className="btn small"
                  disabled={launchingUrl === selectedCol.url}
                  onClick={() => void launchAlbumPlay(selectedCol, "party")}
                  title="Listening Party with NQ DJ host commentary"
                >
                  PARTY MC
                </button>
              )}
            </div>
            <div className="table-wrap">
              {colLoading ? (
                <div className="empty dim">Loading tracklist from YouTube Music...</div>
              ) : !(selectedCol.tracks?.length) ? (
                <div className="empty dim">No tracks listed. Click AUTO MIX ▶ above to pull and mix directly.</div>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th className="num">#</th>
                      <th>ARTIST</th>
                      <th>TITLE</th>
                      <th className="num">BPM</th>
                      <th className="num">KEY</th>
                      <th className="num">TIME</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {selectedCol.tracks.map((t, idx) => {
                      const st = status[t.id];
                      const adding = t.adding || (st && st.stage !== "done" && st.stage !== "error");
                      return (
                        <tr key={t.id} onDoubleClick={() => void pullAndMix(t)}>
                          <td className="num mono dim">{idx + 1}</td>
                          <td className="ellipsis">{t.artist}</td>
                          <td className="t-title ellipsis">{t.title}</td>
                          <td className="num mono">{t.bpm ? t.bpm.toFixed(0) : "-"}</td>
                          <td className="num mono key">{t.camelot ?? "-"}</td>
                          <td className="num mono dim">{t.duration ? fmtTime(t.duration).slice(0, -2) : "-"}</td>
                          <td className="num row-actions">
                            {t.added && t.track_id ? (
                              <>
                                <button className="btn tiny go" onClick={() => onMixIn(t.track_id!)}>MIX ▶</button>
                                <button className="btn tiny" onClick={() => onLoad(t.track_id!)}>LOAD</button>
                              </>
                            ) : adding ? (
                              <span className="mono adding">{st?.stage === "analysing" ? "ANALYSING" : "PULLING"}</span>
                            ) : (
                              <>
                                <button className="btn tiny go" onClick={() => void pullAndMix(t)}>MIX ▶</button>
                                <button
                                  className="btn tiny"
                                  onClick={() => void api.streamAdd(t.id, t.permalink).catch((e) => onError(e.message))}
                                >
                                  + ADD
                                </button>
                              </>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        ) : busy ? (
          <div className="empty dim">Searching YouTube Music {subMode}...</div>
        ) : collections.length === 0 ? (
          <div className="empty dim">
            No {subMode} found for "{activeQuery}". Try another artist/genre or paste any YouTube Music playlist URL above.
          </div>
        ) : (
          <div className="album-grid collection-grid">
            {collections.map((c) => {
              const isBusy = launchingUrl === c.url;
              return (
                <div key={`${c.id}-${c.url}`} className="album-card collection-card" onClick={() => void openCollection(c)}>
                  <div className="album-art">
                    {c.artwork ? <img src={c.artwork} alt={c.title} /> : <span className="mono">YT</span>}
                  </div>
                  <div className="album-meta">
                    <div className="album-title ellipsis" title={c.title}>{c.title}</div>
                    <div className="album-artist dim ellipsis">{c.artist}</div>
                    <div className="mono small dim ellipsis">
                      {c.kind === "album" ? "ALBUM" : "PLAYLIST"}
                      {c.year ? ` · ${c.year}` : ""}
                      {c.track_count ? ` · ${c.track_count} tracks` : ""}
                    </div>
                  </div>
                  <div className="album-actions" onClick={(e) => e.stopPropagation()}>
                    <button
                      className="btn tiny go"
                      disabled={isBusy}
                      onClick={() => void launchAutoMix(c, 0)}
                      title="Pull and harmonically DJ auto-mix this entire collection"
                    >
                      {isBusy ? "..." : "AUTO MIX"}
                    </button>
                    {onStartOnlineAlbum && (
                      <button
                        className="btn tiny"
                        disabled={isBusy}
                        onClick={() => void launchAlbumPlay(c, "purist")}
                        title={c.kind === "album" ? "Play front-to-back gapless" : "Play in playlist order"}
                      >
                        {c.kind === "album" ? "PURIST" : "ORDER"}
                      </button>
                    )}
                    {c.kind === "album" && onStartOnlineAlbum && (
                      <button
                        className="btn tiny"
                        disabled={isBusy}
                        onClick={() => void launchAlbumPlay(c, "party")}
                        title="Listening Party with NQ DJ MC"
                      >
                        PARTY
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )
      ) : (
        <div className="table-wrap">
          {busy ? (
            <div className="empty dim">Searching YouTube Music...</div>
          ) : sortedResults.length === 0 ? (
            <div className="empty dim">No tracks found. Search an artist/track or paste a YouTube or TikTok URL above.</div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>ARTIST</th>
                  <th>TITLE</th>
                  <th className="num">FIT</th>
                  <th className="num">BPM</th>
                  <th className="num">KEY</th>
                  <th className="num">ENERGY</th>
                  <th className="num">TIME</th>
                  <th className="num">VIEWS</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {sortedResults.map((t) => {
                  const st = status[t.id];
                  const adding = t.adding || (st && st.stage !== "done" && st.stage !== "error");
                  const fit = harmonicFit(t, refCamelot, refBpm);
                  const isPendingMix = pendingMixId.current === t.id;
                  return (
                    <tr
                      key={t.id}
                      draggable={!!(t.added && t.track_id)}
                      onDragStart={(e) => {
                        if (t.track_id) {
                          e.dataTransfer.setData("text/nqdj-track", String(t.track_id));
                          e.dataTransfer.effectAllowed = "copy";
                        }
                      }}
                      onDoubleClick={() => void pullAndMix(t)}
                      title="Double-click to analyse BPM/key and smoothly mix in"
                    >
                      <td className="ellipsis">{t.artist}</td>
                      <td className="t-title ellipsis">
                        {t.permalink ? (
                          <a href={t.permalink} target="_blank" rel="noreferrer">
                            {t.title}
                          </a>
                        ) : (
                          t.title
                        )}
                        <span className={`src-badge ${t.platform === "tiktok" ? "tiktok" : "youtube"}`}>
                          {t.platform === "tiktok" ? "TIKTOK" : "YT MUSIC"}
                        </span>
                      </td>
                      <td className="num">
                        {fit.label ? <span className={`fit-badge ${fit.cls}`}>{fit.label}</span> : <span className="dim">-</span>}
                      </td>
                      <td className="num mono">{t.bpm ? t.bpm.toFixed(0) : "-"}</td>
                      {(() => {
                        const kd = refCamelot && t.camelot ? camelotDist(refCamelot, t.camelot) : null;
                        const cls = kd === null ? "" : kd === 0 ? "k0" : kd === 1 ? "k1" : kd === 2 ? "k2" : "";
                        return (
                          <td className={`num mono key ${cls}`} title={t.key ?? ""}>
                            {t.camelot ?? t.key ?? "-"}
                          </td>
                        );
                      })()}
                      <td
                        className="num"
                        title={t.energy == null ? "Energy is measured when the track is added" : `energy ${t.energy.toFixed(2)}`}
                      >
                        <span className={`ebar ${t.energy == null ? "unknown" : ""}`}>
                          <i style={{ width: `${(t.energy ?? 0) * 100}%` }} />
                        </span>
                      </td>
                      <td className="num mono dim">{t.duration ? fmtTime(t.duration).slice(0, -2) : "-"}</td>
                      <td className="num mono dim">
                        {t.plays >= 1_000_000
                          ? `${(t.plays / 1_000_000).toFixed(1)}M`
                          : t.plays >= 1000
                            ? `${(t.plays / 1000).toFixed(1)}k`
                            : t.plays || "-"}
                      </td>
                      <td className="num row-actions">
                        {t.added && t.track_id ? (
                          <>
                            <button
                              className="btn tiny go"
                              onClick={() => onMixIn(t.track_id!)}
                              title="Smoothly mix this track in right now using NQ DJ's BPM/key transition brain"
                            >
                              MIX ▶
                            </button>
                            <button className="btn tiny" onClick={() => onLoad(t.track_id!)} title="Queue next / load onto the idle deck">
                              LOAD
                            </button>
                          </>
                        ) : st?.stage === "error" ? (
                          <button
                            className="btn tiny warn"
                            title={st.error}
                            onClick={() => void api.streamAdd(t.id, t.permalink).catch((e) => onError(e.message))}
                          >
                            RETRY
                          </button>
                        ) : adding ? (
                          <span className="mono adding">
                            {isPendingMix ? "MIXING SOON" : st?.stage === "analysing" ? "ANALYSING" : "PULLING"}
                          </span>
                        ) : (
                          <>
                            <button
                              className="btn tiny go"
                              onClick={() => void pullAndMix(t)}
                              title="Pull, analyse BPM & key, and smoothly mix in as soon as ready"
                            >
                              MIX ▶
                            </button>
                            <button
                              className="btn tiny"
                              onClick={() => void api.streamAdd(t.id, t.permalink).catch((e) => onError(e.message))}
                              title="Pull and analyse BPM/key into station crate"
                            >
                              + ADD
                            </button>
                          </>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
