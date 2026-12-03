import { useEffect, useState } from "react";
import { api, type Settings } from "../api";
import { Field, Segmented, Select, Slider, Switch } from "../components/ui";

/** How videos are produced and exported. Model choices live on the Models page. */
export function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null);
  useEffect(() => {
    api.settings().then((r) => setSettings(r.settings));
  }, []);
  if (!settings) return <div className="page muted">Loading…</div>;
  const save = async (patch: any) => setSettings((await api.saveSettings(patch)).settings);
  const r = settings.render;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Settings</h1>
          <p className="muted">Voice, music and export defaults for every video.</p>
        </div>
      </div>

      <section className="settings-section">
        <div className="sec-title">
          <h3>Voice-over</h3>
        </div>
        <div className="sec-body">
          <Field label="Speaking speed">
            <Slider value={settings.speech.tts.speed} min={0.7} max={1.4} step={0.05} onChange={(v) => save({ speech: { tts: { speed: v } } })} format={(v) => `${v.toFixed(2)}×`} />
          </Field>
          <Switch
            checked={settings.speech.verifyNarration}
            onChange={(v) => save({ speech: { verifyNarration: v } })}
            label="Listen back to every line"
            hint="Speech-to-text checks the voice-over and flags mispronunciations."
          />
        </div>
      </section>

      <section className="settings-section">
        <div className="sec-title">
          <h3>Music</h3>
        </div>
        <div className="sec-body">
          <Switch checked={r.music} onChange={(v) => save({ render: { music: v } })} label="Generated soundtrack" hint="Composed to the story and ducked automatically under the voice." />
          {r.music && (
            <Field label="Soundtrack engine" hint="The built-in composer writes the music in code, on the film's tempo, so every cut lands on the beat. MusicGen (experimental) generates audio with an AI model on your CPU and takes minutes.">
              <Segmented
                value={r.musicEngine}
                onChange={(v) => save({ render: { musicEngine: v } })}
                options={[
                  { value: "procedural", label: "Built-in composer" },
                  { value: "musicgen", label: "MusicGen (experimental)" },
                ]}
              />
            </Field>
          )}
          {r.music && (
            <Field label="Music volume">
              <Slider value={r.musicVolume} min={0} max={1} step={0.05} onChange={(v) => save({ render: { musicVolume: v } })} format={(v) => `${Math.round(v * 100)}%`} />
            </Field>
          )}
        </div>
      </section>

      <section className="settings-section">
        <div className="sec-title">
          <h3>Export</h3>
        </div>
        <div className="sec-body">
          <div className="grid-2">
            <Field label="Default quality">
              <Select
                value={r.quality}
                onChange={(v) => save({ render: { quality: v } })}
                options={[
                  { value: "draft", label: "Draft", hint: "Fastest, 540p" },
                  { value: "standard", label: "Standard" },
                  { value: "looks", label: "High" },
                  { value: "high", label: "Delivery", hint: "Best quality, slowest" },
                ]}
              />
            </Field>
            <Field label="Frame rate">
              <Segmented value={r.fps} onChange={(v) => save({ render: { fps: v } })} options={[24, 30, 60].map((n) => ({ value: n, label: `${n} fps` }))} />
            </Field>
          </div>
          <Field label="Scene transition">
            <Segmented
              value={r.transition}
              onChange={(v) => save({ render: { transition: v } })}
              options={[
                { value: "fade", label: "Dissolves" },
                { value: "none", label: "Hard cuts" },
              ]}
            />
          </Field>
          <Switch checked={r.gpuEncode} onChange={(v) => save({ render: { gpuEncode: v } })} label="GPU encoding" hint="NVENC, AMF or QSV. Faster exports on supported graphics cards." />
        </div>
      </section>

      <section className="settings-section">
        <div className="sec-title">
          <h3>Connections</h3>
          <p className="small muted">Local services LocalReel talks to.</p>
        </div>
        <div className="sec-body">
          <div className="grid-2">
            <Field label="Ollama">
              <input className="input mono" defaultValue={settings.ollamaUrl} onBlur={(e) => save({ ollamaUrl: e.target.value })} />
            </Field>
            <Field label="Speech service">
              <input className="input mono" defaultValue={settings.sidecarUrl} onBlur={(e) => save({ sidecarUrl: e.target.value })} />
            </Field>
          </div>
          <Field label="Chrome path" hint="Leave empty to detect automatically.">
            <input className="input mono" defaultValue={r.browserPath ?? ""} placeholder="Auto-detect" onBlur={(e) => save({ render: { browserPath: e.target.value || undefined } })} />
          </Field>
        </div>
      </section>
    </div>
  );
}
