const SHORTCUTS: [string, string][] = [
  ["Space", "Play / pause the live deck"],
  ["Q / W", "Cue deck A / deck B"],
  ["Shift + A", "AUTO on / off"],
  ["M", "Mix now (AUTO, when the next mix is ready)"],
  ["N", "Pick another next track"],
  ["R", "Wheel up / reload the drop (spinback + siren + jump to hook)"],
  ["1 - 6", "Soundboard: horn, siren, log drum, whistle, laser, 808"],
  ["7 - 0", "From the songs: vocal, beat, mashup, clean ad-lib"],
  ["Z X C V B", "Riser, crash, scratch, clap build, shout"],
  ["S D F G H", "Reverse, stab, percussion, synth drop, crowd"],
  ["/", "Ask NQ DJ: type a request (or hold TALK and say it)"],
  ["?", "Show / hide this list"],
  ["Esc", "Close"],
];

const MOUSE: [string, string][] = [
  ["Drag a track onto a deck", "Load it (with AUTO on: queue it next)"],
  ["Double-click a track", "Mix it in smoothly, right now"],
  ["Click a waveform", "Seek"],
  ["Double-click a knob", "Reset it"],
  ["Shift-click SCAN", "Re-analyse the whole library"],
];

export function HelpOverlay({ onClose }: { onClose: () => void }) {
  return (
    <div className="help-backdrop" onPointerDown={onClose} role="presentation">
      <div className="help" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts" onPointerDown={(e) => e.stopPropagation()}>
        <header className="help-head">
          <span className="panel-title">NQ DJ SHORTCUTS</span>
          <button className="btn tiny" onClick={onClose}>CLOSE</button>
        </header>
        <div className="help-cols">
          <div>
            <div className="lbl">KEYBOARD</div>
            {SHORTCUTS.map(([k, what]) => (
              <div key={k} className="help-row"><kbd>{k}</kbd><span>{what}</span></div>
            ))}
          </div>
          <div>
            <div className="lbl">MOUSE</div>
            {MOUSE.map(([k, what]) => (
              <div key={k} className="help-row wide"><b>{k}</b><span>{what}</span></div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
