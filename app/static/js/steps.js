// The six steps and how each one's status is derived. Everything here is a pure function of server state,
// so reloading the page always lands in a consistent place.

export const STEPS = [
  { id: "docs", label: "Documentation" },
  { id: "data", label: "Data" },
  { id: "generate", label: "Generate" },
  { id: "review", label: "Review" },
  { id: "test", label: "Test" },
  { id: "approve", label: "Approve" },
];

/** The latest test run, only if it belongs to the connector currently shown. */
export const currentRun = (S) => (S.latest_run && S.latest_run.spec_hash === S.spec_hash ? S.latest_run : null);

export const isValid = (S) => S.validation?.status === "valid";
export const isStale = (S) => Boolean(currentRun(S)) && S.credential_stale;

const ORIGIN_NOTE = (p) => p.mode === "example" ? "Hand-written example" : (p.mode === "replay" ? `Saved ${p.provider_label ?? "Gemini"} output` : (p.provider_label ?? "Gemini"));

/** -> {state: done|bad|warn|todo, available, note} per step id. */
export function stepStates(S) {
  const run = currentRun(S);
  const gen = S.generation;
  const approved = Boolean(S.approval);
  return {
    docs: { state: S.source ? "done" : "todo", available: true,
      note: S.source ? `${S.source.pages.length} pages loaded` : "Not loaded" },
    data: { state: gen ? "done" : "todo", available: Boolean(S.source),
      note: S.source ? `${S.datasets.length} dataset${S.datasets.length === 1 ? "" : "s"}` : "Needs documentation" },
    generate: { state: gen ? "done" : (S.generation_error?.kind === "generate" ? "bad" : "todo"), available: Boolean(S.source),
      note: gen ? (gen.provenance.repair ? `${gen.provenance.provider_label ?? "Gemini"}, fix ${gen.provenance.repair.round}` : ORIGIN_NOTE(gen.provenance)) : (S.generation_error?.kind === "generate" ? "Last attempt failed" : "Not generated") },
    review: { state: !gen ? "todo" : (isValid(S) ? "done" : "bad"), available: Boolean(gen),
      note: !gen ? "Needs a connector" : (isValid(S) ? "Validated" : `${S.validation.error_count} blocking issue(s)`) },
    test: { state: !run ? "todo" : (isStale(S) ? "warn" : (run.passed ? "done" : "bad")), available: S.code_available,
      note: !S.code_available ? "Needs a valid connector" : !run ? "Not run" : (isStale(S) ? "Retest required" : (run.passed ? "Passed" : "Failed")) },
    approve: { state: approved ? "done" : "todo", available: S.code_available,
      note: approved ? "Approved" : (S.eligibility.eligible ? "Ready to approve" : (S.code_available ? "Blocked until tests pass" : "Needs a valid connector")) },
  };
}

/** Where a visitor should land: the first thing that still needs doing. */
export function nextStep(S) {
  const states = stepStates(S);
  if (!S.source) return "docs";
  if (!S.generation) return "generate";
  if (states.review.state === "bad") return "review";
  if (states.test.state !== "done") return "test";
  return "approve";
}
