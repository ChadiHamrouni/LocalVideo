/** Model discovery for the Models page (no inference happens in Node; see sidecar/ai). */
/** Installed Ollama models with their capabilities (vision, tools, thinking...). */
export async function listOllamaModels(ollamaUrl: string) {
  const tags: any = await (await fetch(`${ollamaUrl}/api/tags`)).json();
  const models = await Promise.all(
    (tags.models ?? []).map(async (m: any) => {
      let capabilities: string[] = [];
      try {
        const show: any = await (
          await fetch(`${ollamaUrl}/api/show`, { method: "POST", body: JSON.stringify({ model: m.name }) })
        ).json();
        capabilities = show.capabilities ?? [];
      } catch {
        /* ignore */
      }
      return {
        name: m.name as string,
        sizeGB: Math.round((m.size / 1e9) * 10) / 10,
        family: m.details?.family as string | undefined,
        parameterSize: m.details?.parameter_size as string | undefined,
        quantization: m.details?.quantization_level as string | undefined,
        capabilities,
      };
    }),
  );
  return models.sort((a, b) => a.name.localeCompare(b.name));
}
