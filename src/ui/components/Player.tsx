import { forwardRef, useImperativeHandle, useRef } from "react";
import type { Project } from "../api";

export interface PlayerHandle {
  seek: (t: number) => void;
}

declare module "react" {
  // eslint-disable-next-line @typescript-eslint/no-namespace
  namespace JSX {
    interface IntrinsicElements {
      "hyperframes-player": any;
    }
  }
}

/** HyperFrames' own player: the preview *is* the renderer, so what you see is what you export. */
export const Player = forwardRef<PlayerHandle, { project: Project }>(function Player({ project }, ref) {
  const el = useRef<any>(null);
  useImperativeHandle(ref, () => ({
    seek: (t: number) => {
      el.current?.seek?.(t);
      el.current?.pause?.();
    },
  }));
  const ratio = project.aspect === "16:9" ? "16/9" : project.aspect === "9:16" ? "9/16" : "1/1";
  const [w, h] = project.aspect === "16:9" ? [1920, 1080] : project.aspect === "9:16" ? [1080, 1920] : [1080, 1080];
  if (!project.scenes.length) return <div className="player-empty" style={{ aspectRatio: ratio }}>Preview appears here</div>;
  return (
    <hyperframes-player
      key={project.updatedAt}
      ref={el}
      src={`/files/projects/${project.id}/preview/index.html?v=${project.updatedAt}`}
      width={w}
      height={h}
      controls
      // Fits its panel like a program monitor: as large as possible without cropping or overflowing.
      style={{ width: `min(100cqw, calc(100cqh * ${ratio.replace("/", " / ")}))`, aspectRatio: ratio, display: "block", borderRadius: 10, overflow: "hidden", background: "#000" }}
    />
  );
});
