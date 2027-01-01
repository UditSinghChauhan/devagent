import { Mark } from "./Mark";
import type { Index, ListedAttempt, Outcome } from "./types";
import { HARNESS, OUTCOME } from "./words";

/** The attempts by issue, in the order of the index. */
export function byTask(attempts: ListedAttempt[]): ListedAttempt[][] {
  const tasks = new Map<string, ListedAttempt[]>();
  for (const a of attempts) tasks.set(a.task_id, [...(tasks.get(a.task_id) ?? []), a]);
  return [...tasks.values()];
}

/** One row per issue, with its attempts side by side. With a filter: every issue that has such an attempt. */
export function TaskTable({ index, only }: { index: Index; only: Outcome | null }) {
  const rows = byTask(index.attempts).filter((row) => !only || row.some((a) => a.outcome === only));
  return (
    <table className="tasks">
      <thead>
        <tr>
          <th scope="col">Issue</th>
          {index.conditions.map((c) => <th key={c} scope="col">{HARNESS[c].name}</th>)}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const { task_id, issue_title, repo } = row[0]!;
          return (
            <tr key={task_id}>
              <th scope="row">
                <span className="title">{issue_title}</span>
                <span className="meta">{repo ?? task_id}</span>
              </th>
              {index.conditions.map((c) => {
                const a = row.find((x) => x.condition === c);
                return (
                  <td key={c}>
                    <span className="who" aria-hidden="true">{c}</span>
                    {a ? (
                      <a href={`#/attempt/${a.attempt_id}`} aria-label={`${OUTCOME[a.outcome]}, ${c} on ${issue_title}`}>
                        <Mark outcome={a.outcome}>{OUTCOME[a.outcome]}</Mark>
                      </a>
                    ) : (
                      <span className="quiet">Not completed</span>
                    )}
                  </td>
                );
              })}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
