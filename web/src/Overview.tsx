import { useState } from "react";
import { Mark } from "./Mark";
import { Result } from "./Result";
import { TaskTable } from "./TaskTable";
import type { DataSet, ListedAttempt, Outcome } from "./types";
import { HARNESS, OUTCOME, plural } from "./words";

const link = (a: ListedAttempt) => `#/attempt/${a.attempt_id}`;

export function Overview({ set: { index, tables } }: { set: DataSet }) {
  const [only, setOnly] = useState<Outcome | null>(null);
  const present = (Object.keys(OUTCOME) as Outcome[]).filter((o) =>
    index.attempts.some((a) => a.outcome === o),
  );
  const shown = index.attempts.filter((a) => !only || a.outcome === only);
  const first = index.attempts.find((a) => a.condition === "P" && a.outcome === "resolved");
  const missing = (["B0", "B1", "P"] as const).filter((c) => !index.conditions.includes(c));
  const { superseded, unfinished } = index.not_shown;

  return (
    <>
      <section className="intro">
        <h1>Can a coding agent tell when its own patch is wrong?</h1>
        <p>
          DevAgent gives one language model real GitHub issues to fix, in different harnesses. The
          question is whether a harness that checks each patch submits fewer wrong ones. This site
          replays what the model did, step by step.
        </p>
        {first && (
          <p>
            <a className="start" href={link(first)}>
              Replay a fix by the pipeline
            </a>
          </p>
        )}
      </section>

      {tables && <Result tables={tables} />}

      <section>
        <h2>The harnesses</h2>
        <dl className="harnesses">
          {(["B0", "B1", "P"] as const).map((c) => (
            <div key={c}>
              <dt>{HARNESS[c].name}</dt>
              <dd>{HARNESS[c].what}</dd>
            </div>
          ))}
        </dl>
        {missing.length > 0 && (
          <p className="quiet">This set of attempts has none by {missing.join(" or ")}.</p>
        )}
      </section>

      <section>
        <h2>Attempts</h2>
        {tables && <p>Each row is one issue. Choose an outcome to see every issue on which at least one harness had it.</p>}
        <div className="filters" role="group" aria-label={tables ? "Show issues by outcome" : "Show attempts by outcome"}>
          <button type="button" aria-pressed={only === null} onClick={() => setOnly(null)}>
            All
          </button>
          {present.map((o) => (
            <button key={o} type="button" aria-pressed={only === o} onClick={() => setOnly(o)}>
              {OUTCOME[o]}
            </button>
          ))}
        </div>
        {tables ? <TaskTable index={index} only={only} /> : <ul className="attempts">
          {shown.map((a) => (
            <li key={a.attempt_id}>
              <a href={link(a)}>
                <span className="title">{a.issue_title}</span>
                <span className="meta">
                  {a.repo ?? a.task_id}, attempted by {a.condition} in {plural(a.calls, "model call")}
                </span>
                <Mark outcome={a.outcome}>{OUTCOME[a.outcome]}</Mark>
              </a>
            </li>
          ))}
        </ul>}
        {superseded + unfinished > 0 && (
          <p className="quiet">
            Not shown: {[
              superseded && `${plural(superseded, "attempt")} that a provider or system failure cut short and that ran again`,
              unfinished && `${plural(unfinished, "attempt")} without an outcome`,
            ].filter(Boolean).join(", and ")}.
          </p>
        )}
        {index.declared_incomplete.map((d) => (
          <p key={`${d.task_id} ${d.condition}`} className="quiet">
            {d.condition} on {d.task_id} was declared incomplete: {d.reason}
          </p>
        ))}
      </section>
    </>
  );
}
