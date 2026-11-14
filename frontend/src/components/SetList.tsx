import { useEffect, useState } from "react";
import { api } from "../api";
import type { HistoryRow } from "../types";

const clock = (s: number) => {
  const t = Math.max(0, Math.floor(s));
  const h = Math.floor(t / 3600);
  const mm = Math.floor((t % 3600) / 60).toString().padStart(h ? 2 : 1, "0");
  const ss = (t % 60).toString().padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
};

/** The tracklist of the current set, live: what played, when, and how it was mixed in. */
export function SetList({ refresh, onClose }: { refresh: number; onClose: () => void }) {
  const [rows, setRows] = useState<HistoryRow[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    api.history()
      .then((r) => {
        if (alive) {
          setRows(r);
          setFailed(false);
        }
      })
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [refresh]);

  const start = rows?.[0]?.started_at ?? 0;
  const last = rows?.[rows.length - 1]?.started_at ?? 0;
  return (
    <div className="learned setlist">
      <div className="learned-head">
        <span className="lbl">
          SET LIST{rows?.length ? ` · ${rows.length} track${rows.length === 1 ? "" : "s"} · ${clock(last - start)}` : ""}
        </span>
        <a className="btn tiny" href={api.exportUrl("txt")} title="Download the tracklist as text">TXT</a>
        <a className="btn tiny" href={api.exportUrl("json")} title="Download the tracklist and every decision as JSON">JSON</a>
        <button className="btn tiny" onClick={onClose}>CLOSE</button>
      </div>
      {failed ? <div className="dim">Could not load the set list - is the backend running?</div>
        : rows === null ? <div className="dim">Loading...</div>
        : rows.length === 0 ? <div className="dim">Nothing played yet. Turn AUTO on or mix a track in.</div>
        : (
          <div className="setlist-rows">
            {[...rows].reverse().map((r, i) => (
              <div key={r.id} className={`setlist-row ${i === 0 ? "now" : ""}`}>
                <span className="mono dim">{String(rows.length - i).padStart(2, "0")}</span>
                <span className="mono dim">{clock(r.started_at - start)}</span>
                <span className="ellipsis">
                  {r.title ? `${r.artist ? r.artist + " - " : ""}${r.title}` : <span className="dim">(removed track)</span>}
                </span>
                <span className="mono dim">{r.bpm ? r.bpm.toFixed(0) : "--"} · {r.camelot ?? "--"}</span>
                <span className="dim">{(r.transition ?? "start").replace(/_/g, " ")}</span>
              </div>
            ))}
          </div>
        )}
    </div>
  );
}
