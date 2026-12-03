import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Icon } from "./icons";

// ---------------------------------------------------------------- Button
type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  icon?: string;
  iconOnly?: boolean;
  loading?: boolean;
};
export function Button({ variant = "secondary", size = "md", icon, iconOnly, loading, className = "", children, ...rest }: BtnProps) {
  const cls = ["btn", variant !== "secondary" && variant, size === "sm" && "sm", iconOnly && "icon", className].filter(Boolean).join(" ");
  return (
    <button className={cls} {...rest}>
      {loading ? <span className="spinner" /> : icon ? <Icon name={icon} size={size === "sm" ? 16 : 18} /> : null}
      {!iconOnly && children}
    </button>
  );
}

// ---------------------------------------------------------------- Field
export function Field({ label, hint, wide, children }: { label?: ReactNode; hint?: ReactNode; wide?: boolean; children: ReactNode }) {
  return (
    <label className={`field${wide ? " wide" : ""}`}>
      {label && <span className="label">{label}</span>}
      {children}
      {hint && <span className="hint">{hint}</span>}
    </label>
  );
}

// ---------------------------------------------------------------- Select (custom listbox)
export interface Option<T extends string | number = string> {
  value: T;
  label: ReactNode;
  hint?: ReactNode;
  group?: string;
  disabled?: boolean;
}
export function Select<T extends string | number>({
  value,
  options,
  onChange,
  disabled,
  size,
  placeholder = "Select…",
  ariaLabel,
}: {
  value: T;
  options: Option<T>[];
  onChange: (v: T) => void;
  disabled?: boolean;
  size?: "sm";
  placeholder?: string;
  ariaLabel?: string;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [up, setUp] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const id = useId();
  const current = options.find((o) => o.value === value);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const openMenu = () => {
    if (disabled) return;
    const r = ref.current?.getBoundingClientRect();
    setUp(!!r && window.innerHeight - r.bottom < 280 && r.top > 300);
    setActive(Math.max(0, options.findIndex((o) => o.value === value)));
    setOpen(true);
  };
  const choose = (o: Option<T>) => {
    if (o.disabled) return;
    onChange(o.value);
    setOpen(false);
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (!open && (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      openMenu();
      return;
    }
    if (!open) return;
    if (e.key === "Escape") setOpen(false);
    else if (e.key === "ArrowDown") setActive((a) => Math.min(options.length - 1, a + 1));
    else if (e.key === "ArrowUp") setActive((a) => Math.max(0, a - 1));
    else if (e.key === "Enter") choose(options[active]);
    else return;
    e.preventDefault();
  };

  let lastGroup: string | undefined;
  return (
    <div className={`select${open ? " open" : ""}`} ref={ref}>
      <button
        type="button"
        className={`select-btn${size === "sm" ? " sm" : ""}`}
        onClick={() => (open ? setOpen(false) : openMenu())}
        onKeyDown={onKey}
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={id}
        aria-label={ariaLabel}
      >
        <span className="ellipsis">{current ? current.label : <span className="subtle">{placeholder}</span>}</span>
        <span className="chev">
          <Icon name="chevron" size={16} />
        </span>
      </button>
      {open && (
        // preventDefault: a Select usually sits in a Field (<label>), and a label passes clicks on its contents to its
        // control (this Select's button), which reopened the menu right after a choice.
        <div className={`select-pop${up ? " up" : ""}`} role="listbox" id={id} onClick={(e) => e.preventDefault()}>
          {options.map((o, i) => {
            const head = o.group && o.group !== lastGroup ? <div className="select-group">{o.group}</div> : null;
            lastGroup = o.group;
            return (
              <div key={String(o.value)}>
                {head}
                <div
                  role="option"
                  aria-selected={o.value === value}
                  className={`select-opt${i === active ? " active" : ""}${o.value === value ? " selected" : ""}${o.disabled ? " disabled" : ""}`}
                  onMouseEnter={() => setActive(i)}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => choose(o)}
                >
                  <div className="opt-main">
                    <div className="ellipsis">{o.label}</div>
                    {o.hint && <div className="opt-hint">{o.hint}</div>}
                  </div>
                  {o.value === value && (
                    <span className="check">
                      <Icon name="check" size={16} />
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- Switch
export function Switch({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; hint?: ReactNode }) {
  return (
    <div className="switch-row" onClick={() => onChange(!checked)}>
      <button type="button" role="switch" aria-checked={checked} className={`switch${checked ? " on" : ""}`} onClick={(e) => (e.stopPropagation(), onChange(!checked))} />
      <div>
        <div>{label}</div>
        {hint && <div className="small subtle">{hint}</div>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- Slider
export function Slider({ value, min, max, step, onChange, format }: { value: number; min: number; max: number; step: number; onChange: (v: number) => void; format?: (v: number) => string }) {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  const fill = `${((v - min) / (max - min)) * 100}%`;
  return (
    <div className="row gap-12">
      <input
        className="slider"
        type="range"
        min={min}
        max={max}
        step={step}
        value={v}
        style={{ ["--fill" as any]: fill }}
        onChange={(e) => setV(Number(e.target.value))}
        onPointerUp={() => v !== value && onChange(v)}
        onKeyUp={() => v !== value && onChange(v)}
      />
      <span className="mono small muted" style={{ minWidth: 44, textAlign: "right" }}>
        {format ? format(v) : v}
      </span>
    </div>
  );
}

// ---------------------------------------------------------------- Segmented
export function Segmented<T extends string | number>({ value, options, onChange }: { value: T; options: Array<{ value: T; label: ReactNode }>; onChange: (v: T) => void }) {
  return (
    <div className="segmented" role="radiogroup">
      {options.map((o) => (
        <button key={String(o.value)} type="button" role="radio" aria-checked={o.value === value} className={o.value === value ? "on" : ""} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- time
const fmt = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
export const fullDate = (ts: number) => fmt.format(new Date(ts));
export function timeAgo(ts: number, now = Date.now()) {
  const s = Math.max(0, (now - ts) / 1000);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 172800) return "yesterday";
  if (s < 7 * 86400) return `${Math.round(s / 86400)} days ago`;
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" }).format(new Date(ts));
}
export const secs = (n: number) => `${Math.floor(n / 60)}:${String(Math.floor(n % 60)).padStart(2, "0")}`;
