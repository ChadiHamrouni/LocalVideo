import { useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "./icons";
import { secs } from "./ui";

/** Compact voice-over player: play/pause, a waveform-style scrubber and time. Replaces the native <audio> bar. */
export function AudioPlayer({ src, seed = src, extra }: { src: string; seed?: string; extra?: React.ReactNode }) {
  const el = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [t, setT] = useState(0);
  const [dur, setDur] = useState(0);

  // Deterministic bar heights per clip so it reads as a waveform without decoding audio.
  const bars = useMemo(() => {
    let h = 0;
    for (const c of seed) h = (h * 31 + c.charCodeAt(0)) >>> 0;
    return Array.from({ length: 44 }, (_, i) => {
      h = (h * 1103515245 + 12345) >>> 0;
      const env = Math.sin((Math.PI * (i + 0.5)) / 44) * 0.6 + 0.4;
      return Math.max(0.18, env * (0.45 + ((h >> 8) % 1000) / 1800));
    });
  }, [seed]);

  useEffect(() => {
    const a = el.current;
    if (!a) return;
    const tick = () => setT(a.currentTime);
    const meta = () => setDur(a.duration || 0);
    const end = () => setPlaying(false);
    a.addEventListener("timeupdate", tick);
    a.addEventListener("loadedmetadata", meta);
    a.addEventListener("ended", end);
    return () => {
      a.removeEventListener("timeupdate", tick);
      a.removeEventListener("loadedmetadata", meta);
      a.removeEventListener("ended", end);
    };
  }, [src]);

  const toggle = () => {
    const a = el.current;
    if (!a) return;
    if (a.paused) a.play().then(() => setPlaying(true)).catch(() => {});
    else (a.pause(), setPlaying(false));
  };
  const seek = (e: React.MouseEvent<HTMLDivElement>) => {
    const a = el.current;
    if (!a || !dur) return;
    const r = e.currentTarget.getBoundingClientRect();
    a.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * dur;
    setT(a.currentTime);
  };
  const done = dur ? t / dur : 0;

  return (
    <div className="audio">
      <audio ref={el} src={src} preload="metadata" />
      <button type="button" className="play" onClick={toggle} aria-label={playing ? "Pause voice-over" : "Play voice-over"}>
        <Icon name={playing ? "pause" : "play"} size={15} />
      </button>
      <div className="track" onClick={seek} role="slider" aria-valuemin={0} aria-valuemax={Math.round(dur)} aria-valuenow={Math.round(t)} aria-label="Seek">
        <div className="bars">
          {bars.map((h, i) => (
            <i key={i} className={i / bars.length < done ? "done" : ""} style={{ height: `${Math.round(h * 100)}%` }} />
          ))}
        </div>
      </div>
      <span className="time">
        {secs(t)} / {secs(dur)}
      </span>
      {extra}
    </div>
  );
}
