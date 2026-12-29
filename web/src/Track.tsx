import type { Attempt, GateRun } from "./types";
import { headline, plural, roleName } from "./words";

/** The stages, with each gate run after the stage whose patch it checked. */
export function withGates(attempt: Attempt): { stage: number; gate: GateRun | null }[] {
  const runs = [...(attempt.pipeline?.gate_runs ?? [])];
  return attempt.timeline.map((s, stage) => ({
    stage,
    gate: s.role === "codegen" || s.role === "debugger" ? (runs.shift() ?? null) : null,
  }));
}

export const jump = (id: string) => (event: React.MouseEvent) => {
  event.preventDefault();
  const node = document.getElementById(id);
  node?.scrollIntoView();
  node?.focus({ preventScroll: true });
};

/** The whole attempt as one line: a tick per model call, and a barrier for each gate run. */
export function Track({ attempt }: { attempt: Attempt }) {
  return (
    <nav className="track" aria-label="The attempt from start to end">
      <ol>
        {withGates(attempt).map(({ stage, gate }) => {
          const s = attempt.timeline[stage]!;
          return [
            <li key={stage} style={{ flexGrow: s.calls }} className={`run ${s.role}`}>
              <a href={`#stage-${stage}`} onClick={jump(`stage-${stage}`)}>
                <span className="ticks" aria-hidden="true">
                  {Array.from({ length: s.calls }, (_, n) => (
                    <i key={n} />
                  ))}
                </span>
                <span className="name">{roleName(s.role, s.round)}</span>
                <span className="count">{plural(s.calls, "call")}</span>
              </a>
            </li>,
            gate && (
              <li key={`${stage}g`} className={`barrier ${gate.passed ? "open" : "shut"}`}>
                <a href="#gate" onClick={jump("gate")}>
                  <span className="arm" aria-hidden="true" />
                  <span className="name">Gate</span>
                  <span className="count">{gate.passed ? "passed" : "rejected"}</span>
                </a>
              </li>
            ),
          ];
        })}
        <li className={`end ${attempt.outcome}`}>{headline(attempt)}</li>
      </ol>
    </nav>
  );
}
