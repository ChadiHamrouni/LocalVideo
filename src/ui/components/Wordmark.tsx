import { useId } from "react";

/** "LocalReel" with its final l drawn as a strip of film (the app's logo). Sized by the surrounding font size. */
export function Wordmark() {
  const holes = useId();
  return (
    <span className="wordmark" aria-label="LocalReel">
      <span aria-hidden="true">LocalRee</span>
      <svg className="wordmark-l" viewBox="0 0 26 100" aria-hidden="true">
        <mask id={holes}>
          <rect width="26" height="100" fill="#fff" />
          {[8, 30, 52, 74].map((y) => (
            <rect key={y} x="8" y={y} width="10" height="12" rx="2" fill="#000" />
          ))}
        </mask>
        <rect width="26" height="100" rx="3" fill="var(--brand)" mask={`url(#${holes})`} />
      </svg>
    </span>
  );
}
