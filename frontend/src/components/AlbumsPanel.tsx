import { useEffect, useState } from "react";
import { api } from "../api";
import type { AlbumGroup, AlbumSessionStatus, OnlineCollection } from "../types";
import { fmtTime } from "./DeckView";

interface Props {
  album: AlbumSessionStatus | null;
  onStartLocal: (alb: AlbumGroup, mode: "purist" | "party", startIndex?: number, crossfadeS?: number) => void;
  onStartOnline: (url: string, title: string, artist: string, mode: "purist" | "party", crossfadeS?: number) => void;
  onAutoMixCollection?: (url: string, title: string, artist: string, kind: "album" | "playlist") => void;
  onSetMode: (mode?: "purist" | "party", crossfadeS?: number) => void;
  onStop: () => void;
  onError: (msg: string) => void;
}

export function AlbumsPanel({ album, onStartLocal, onStartOnline, onAutoMixCollection, onSetMode, onStop, onError }: Props) {
  const [localAlbums, setLocalAlbums] = useState<AlbumGroup[]>([]);
  const [selected, setSelected] = useState<AlbumGroup | null>(null);
  const [q, setQ] = useState("");
  const [onlineMode, setOnlineMode] = useState(false);
  const [onlineResults, setOnlineResults] = useState<OnlineCollection[]>([]);
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    void api.albums().then(setLocalAlbums).catch(() => undefined);
  }, []);

  const searchOnline = async () => {
    const query = q.trim();
    if (!query || searching) return;
    setSearching(true);
    try {
      const res = await api.searchOnlineAlbums(query);
      setOnlineResults(res);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setSearching(false);
    }
  };

  const filteredLocal = localAlbums.filter((a) => {
    const needle = q.trim().toLowerCase();
    return !needle || `${a.title} ${a.artist}`.toLowerCase().includes(needle);
  });

  return (
    <div className="albums-panel">
      <div className="lib-tools">
        <input
          className="search"
          value={q}
          placeholder={onlineMode ? "Search YouTube Music albums or paste playlist URL..." : "Filter local albums by title or artist..."}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && onlineMode) void searchOnline(); }}
        />
        <button
          className={`btn small ${onlineMode ? "on" : ""}`}
          onClick={() => setOnlineMode((v) => !v)}
          title="Switch between your local album crate and YouTube Music full album search"
        >
          {onlineMode ? "ONLINE ALBUMS" : "LOCAL ALBUMS"}
        </button>
        {onlineMode && (
          <button className="btn small go" disabled={searching || !q.trim()} onClick={() => void searchOnline()}>
            {searching ? "SEARCHING..." : "SEARCH"}
          </button>
        )}
      </div>

      {album?.active && (
        <div className="album-banner">
          <div className="album-banner-info">
            <span className="tag">ALBUM MODE</span>
            <b className="ellipsis">{album.title}</b>
            <span className="dim ellipsis">{album.artist}</span>
            <span className="mono dim">TRACK {album.index + 1}/{album.track_count}</span>
          </div>
          <div className="album-banner-ctrls">
            <button
              className={`btn tiny ${album.mode === "purist" ? "on" : ""}`}
              onClick={() => onSetMode("purist")}
              title="Gapless / uninterrupted album listening with zero DJ voice"
            >
              PURIST
            </button>
            <button
              className={`btn tiny ${album.mode === "party" ? "on" : ""}`}
              onClick={() => onSetMode("party")}
              title="Listening Party: NQ DJ shares host notes at key album moments"
            >
              PARTY MC
            </button>
            <label className="album-xfade mono small" title="Crossfade between album tracks (0s = gapless)">
              XFADE {album.crossfade_s.toFixed(0)}s
              <input
                type="range" min={0} max={6} step={1} value={album.crossfade_s}
                onChange={(e) => onSetMode(undefined, Number(e.target.value))}
              />
            </label>
            <button className="btn tiny warn" onClick={onStop}>EXIT ALBUM</button>
          </div>
        </div>
      )}

      {!onlineMode ? (
        selected ? (
          <div className="album-detail">
            <div className="album-detail-head">
              <button className="btn tiny" onClick={() => setSelected(null)}>BACK</button>
              <div className="album-detail-title">
                <b>{selected.title}</b>
                <span className="dim">{selected.artist}{selected.year ? ` · ${selected.year}` : ""} · {selected.track_count} tracks · {fmtTime(selected.duration_s)}</span>
              </div>
              <button className="btn small go" onClick={() => onStartLocal(selected, "purist", 0, 0)}>PLAY PURIST</button>
              <button className="btn small" onClick={() => onStartLocal(selected, "party", 0, 2)}>LISTENING PARTY</button>
            </div>
            <div className="lib-scroll">
              <table className="lib-table">
                <thead>
                  <tr><th>#</th><th>TITLE</th><th>BPM</th><th>KEY</th><th>LEN</th><th /></tr>
                </thead>
                <tbody>
                  {selected.tracks.map((t, idx) => (
                    <tr key={t.id} onDoubleClick={() => onStartLocal(selected, album?.mode ?? "purist", idx)}>
                      <td className="mono dim">{t.track_number ?? idx + 1}</td>
                      <td className="ellipsis">{t.title}</td>
                      <td className="mono">{Math.round(t.bpm)}</td>
                      <td className="mono">{t.camelot}</td>
                      <td className="mono dim">{fmtTime(t.duration)}</td>
                      <td className="act">
                        <button className="btn tiny" onClick={() => onStartLocal(selected, album?.mode ?? "purist", idx)}>PLAY</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : filteredLocal.length === 0 ? (
          <div className="empty-msg dim">
            No tagged local albums found yet. Tag your files with an Album name (or put numbered tracks inside an album folder and SCAN), or switch to <b>LOCAL ALBUMS → ONLINE ALBUMS</b>.
          </div>
        ) : (
          <div className="album-grid">
            {filteredLocal.map((a) => (
              <div key={a.key} className="album-card" onClick={() => setSelected(a)}>
                <div className="album-art">
                  {a.artwork ? <img src={a.artwork} alt={a.title} /> : <span className="mono">{a.title.slice(0, 2).toUpperCase()}</span>}
                </div>
                <div className="album-meta">
                  <div className="album-title ellipsis">{a.title}</div>
                  <div className="album-artist dim ellipsis">{a.artist}</div>
                  <div className="mono small dim">{a.track_count} tracks · {fmtTime(a.duration_s)}</div>
                </div>
                <div className="album-actions" onClick={(e) => e.stopPropagation()}>
                  <button className="btn tiny go" onClick={() => onStartLocal(a, "purist", 0, 0)} title="Play front to back, gapless">PURIST</button>
                  <button className="btn tiny" onClick={() => onStartLocal(a, "party", 0, 2)} title="Listening Party with MC host notes">PARTY</button>
                </div>
              </div>
            ))}
          </div>
        )
      ) : (
        <div className="album-grid">
          {onlineResults.length === 0 ? (
            <div className="empty-msg dim">Search any album name (e.g. "Kaytranada Bubba", "Kendrick Lamar GNX") or paste a YouTube Music album/playlist URL.</div>
          ) : onlineResults.map((a) => (
            <div key={a.id} className="album-card">
              <div className="album-art">
                {a.artwork ? <img src={a.artwork} alt={a.title} /> : <span className="mono">YT</span>}
              </div>
              <div className="album-meta">
                <div className="album-title ellipsis">{a.title}</div>
                <div className="album-artist dim ellipsis">{a.artist}</div>
                <div className="mono small dim">{a.year ? `${a.year}` : "ALBUM"}{a.track_count ? ` · ${a.track_count} tracks` : ""}</div>
              </div>
              <div className="album-actions">
                {onAutoMixCollection && (
                  <button
                    className="btn tiny go"
                    disabled={!a.url}
                    onClick={() => onAutoMixCollection(a.url, a.title, a.artist, "album")}
                    title="Auto-mix this album with NQ DJ's harmonic transition brain"
                  >
                    AUTO MIX
                  </button>
                )}
                <button
                  className="btn tiny"
                  disabled={!a.url}
                  onClick={() => onStartOnline(a.url, a.title, a.artist, "purist", 0)}
                >
                  PURIST
                </button>
                <button
                  className="btn tiny"
                  disabled={!a.url}
                  onClick={() => onStartOnline(a.url, a.title, a.artist, "party", 2)}
                >
                  PARTY
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
