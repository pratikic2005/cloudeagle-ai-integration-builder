// Which model adapters exist (from the server) and which one the visitor has picked.

export const providerList = (S) => S.modes.providers;

/** The picked provider, else the first one that is ready, else the first. */
export function selectedProvider(S, ui) {
  const all = providerList(S);
  return all.find((p) => p.id === ui.provider) ?? all.find((p) => p.ready) ?? all[0];
}

/** Display name of the model that produced a specification. Attempts saved before providers existed were Gemini. */
export const originLabel = (provenance) => provenance?.provider_label ?? "Gemini";
