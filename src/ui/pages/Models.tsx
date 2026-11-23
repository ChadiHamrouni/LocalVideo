import { useEffect, useState } from "react";
import { api, type OllamaModel, type Settings } from "../api";
import { Button, Field, Select, Slider, Switch, type Option } from "../components/ui";

type RoleInfo = { id: string; label: string; help: string; needs: string[] };

/** Which model does what. Everything here can be changed at any time. */
export function ModelsPage() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [roles, setRoles] = useState<RoleInfo[]>([]);
  const [models, setModels] = useState<OllamaModel[]>([]);
  const [speech, setSpeech] = useState<any>(null);
  const [tests, setTests] = useState<Record<string, string>>({});
  const [testing, setTesting] = useState<string | null>(null);

  useEffect(() => {
    api.settings().then((r) => (setSettings(r.settings), setRoles(r.roles)));
    api.models().then((r) => (setModels(r.ollama), setSpeech(r.speech)));
  }, []);
  if (!settings) return <div className="page muted">Loading…</div>;

  const save = async (patch: any) => setSettings((await api.saveSettings(patch)).settings);
  const role = (id: string) => (settings.roles as any)[id];
  const test = async (id: string) => {
    setTesting(id);
    try {
      const r = await api.testRole(id);
      setTests((t) => ({ ...t, [id]: `Answered in ${(r.ms / 1000).toFixed(1)}s` }));
    } catch (e: any) {
      setTests((t) => ({ ...t, [id]: `Failed: ${e.message}` }));
    } finally {
      setTesting(null);
    }
  };

  const tts = speech?.tts?.find((p: any) => p.id === settings.speech.tts.provider);
  const stt = speech?.stt?.[0];

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Models</h1>
          <p className="muted">Pick the local model for each job. On an 8 GB GPU, using one multimodal model for every role avoids reloading.</p>
        </div>
      </div>

      <section className="settings-section">
        <div className="sec-title">
          <h3>Language models</h3>
          <p className="small muted">Served by Ollama, or any OpenAI-compatible server.</p>
        </div>
        <div className="sec-body">
          {roles.map((r) => {
            const cfg = role(r.id);
            const fits = (m: OllamaModel) => r.needs.every((n) => m.capabilities.includes(n));
            const options: Option[] = models.map((m) => ({
              value: m.name,
              label: (
                <>
                  {m.name}
                  {m.capabilities.includes("vision") && <span className="cap">vision</span>}
                </>
              ),
              hint: `${m.parameterSize ?? ""} · ${m.sizeGB} GB${fits(m) ? "" : ` · needs ${r.needs.filter((n) => !m.capabilities.includes(n)).join(", ")}`}`,
              disabled: !fits(m),
            }));
            if (!models.some((m) => m.name === cfg.model)) options.unshift({ value: cfg.model, label: `${cfg.model} (not installed)` });
            return (
              <div key={r.id} className="card role-card">
                <div className="row between gap-12" style={{ marginBottom: 14 }}>
                  <div>
                    <h3>{r.label}</h3>
                    <p className="small muted">{r.help}</p>
                  </div>
                  <Button size="sm" loading={testing === r.id} onClick={() => test(r.id)}>
                    Test
                  </Button>
                </div>
                <div className="grid-2">
                  <Field label="Model">
                    {cfg.provider === "ollama" ? (
                      <Select value={cfg.model} options={options} onChange={(v) => save({ roles: { [r.id]: { model: v } } })} />
                    ) : (
                      <input className="input" defaultValue={cfg.model} onBlur={(e) => save({ roles: { [r.id]: { model: e.target.value } } })} />
                    )}
                  </Field>
                  <Field label="Runs on">
                    <Select
                      value={cfg.provider}
                      onChange={(v) => save({ roles: { [r.id]: { provider: v } } })}
                      options={[
                        { value: "ollama", label: "Ollama" },
                        { value: "openai", label: "OpenAI-compatible server", hint: "llama.cpp, vLLM, LM Studio, cloud" },
                      ]}
                    />
                  </Field>
                  {cfg.provider === "openai" && (
                    <Field label="Server URL" wide>
                      <input className="input" defaultValue={cfg.baseUrl ?? "http://127.0.0.1:8080/v1"} onBlur={(e) => save({ roles: { [r.id]: { baseUrl: e.target.value } } })} />
                    </Field>
                  )}
                  <Field label="Creativity">
                    <Slider value={cfg.temperature} min={0} max={1.2} step={0.05} onChange={(v) => save({ roles: { [r.id]: { temperature: v } } })} format={(v) => v.toFixed(2)} />
                  </Field>
                  <Field label="Context size">
                    <Select
                      value={cfg.numCtx}
                      onChange={(v) => save({ roles: { [r.id]: { numCtx: v } } })}
                      options={[...new Set([2048, 4096, 6144, 8192, 16384, 32768, cfg.numCtx])].sort((a, b) => a - b).map((n) => ({ value: n, label: `${n.toLocaleString()} tokens` }))}
                    />
                  </Field>
                </div>
                <div style={{ marginTop: 14 }}>
                  <Switch checked={cfg.think} onChange={(v) => save({ roles: { [r.id]: { think: v } } })} label="Thinking mode" hint="Slower, sometimes smarter. Off is best for small models." />
                </div>
                {tests[r.id] && <div className="test-out">{tests[r.id]}</div>}
              </div>
            );
          })}
        </div>
      </section>

      <section className="settings-section">
        <div className="sec-title">
          <h3>Voice</h3>
          <p className="small muted">Text-to-speech runs on your CPU.</p>
        </div>
        <div className="sec-body">
          <div className="grid-2">
            <Field label="Voice engine">
              <Select
                value={settings.speech.tts.provider}
                options={(speech?.tts ?? []).map((p: any) => ({ value: p.id, label: p.label }))}
                onChange={(v) => {
                  const p = speech?.tts?.find((x: any) => x.id === v);
                  save({ speech: { tts: { provider: v, voice: p?.voices?.[0], lang: p?.langs?.[0] } } });
                }}
              />
            </Field>
            <Field label="Voice">
              <Select
                value={settings.speech.tts.voice}
                options={(tts?.voices ?? [settings.speech.tts.voice]).map((v: string) => ({ value: v, label: tts?.voiceLabels?.[v] ?? v }))}
                onChange={(v) => save({ speech: { tts: { voice: v } } })}
              />
            </Field>
          </div>
        </div>
      </section>

      <section className="settings-section">
        <div className="sec-title">
          <h3>Speech recognition</h3>
          <p className="small muted">Listens back to every voice-over line and times the on-screen highlights.</p>
        </div>
        <div className="sec-body">
          <Field label="Model">
            <Select
              value={settings.speech.stt.model}
              options={(stt?.models ?? [{ id: settings.speech.stt.model, label: settings.speech.stt.model }]).map((m: any) => ({ value: m.id, label: m.label }))}
              onChange={(v) => save({ speech: { stt: { model: v } } })}
            />
          </Field>
        </div>
      </section>
    </div>
  );
}
