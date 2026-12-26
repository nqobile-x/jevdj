/** Keeps the loaded songs' own ad-libs (clean, complete vocal phrases from the backend) ready to throw in. */

import { api } from "../api";
import type { AdlibClip } from "../types";
import type { Engine } from "./engine";

export interface Adlib extends AdlibClip {
  buffer: AudioBuffer;
}

const SONGS = 5;

export class AdlibBook {
  private songs = new Map<number, Adlib[]>();
  private asked = new Set<number>();
  private turn = 0;

  constructor(private engine: Engine) {}

  has(id: number | null | undefined): boolean {
    return id != null && !!this.songs.get(id)?.length;
  }

  /** The next one for this song, best first, never within 4 s of where the song itself is playing. */
  next(id: number, playhead: number | null): Adlib | null {
    const all = this.songs.get(id) ?? [];
    const free = playhead === null ? all : all.filter((a) => Math.abs(a.start - playhead) > 4);
    const pool = free.length ? free : all;
    return pool.length ? pool[this.turn++ % pool.length] : null;
  }

  /** Get a song's ad-libs in the background. `wanted` turns false when the song leaves the decks. */
  async prepare(id: number, wanted: () => boolean): Promise<void> {
    if (this.asked.has(id)) return;
    this.asked.add(id);
    let done = false;
    try {
      let r = await api.adlibsPrepare(id);
      while (r.status === "preparing" && wanted()) {
        await new Promise((ok) => window.setTimeout(ok, 3000));
        r = await api.adlibsStatus(id);
      }
      done = r.status === "none";
      if (r.status !== "ready" || !wanted()) return;
      const got: Adlib[] = [];
      for (const c of r.clips) {
        const f = await fetch(c.url);
        if (f.ok) got.push({ ...c, buffer: await this.engine.ctx.decodeAudioData(await f.arrayBuffer()) });
      }
      done = got.length > 0;
      this.songs.set(id, got);
      while (this.songs.size > SONGS) {
        const old = this.songs.keys().next().value!;
        this.songs.delete(old);
        this.asked.delete(old);
      }
    } catch {
      /* no ad-libs for this one: the pad has its shouts */
    } finally {
      if (!done) this.asked.delete(id); // may be asked for again later
    }
  }
}
