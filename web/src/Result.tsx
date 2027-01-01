import type { Tables, WithoutExposed } from "./types";
import { HARNESS, plural } from "./words";

const MAIN = "https://github.com/UditSinghChauhan/devagent/blob/main";
export const REPORT = `${MAIN}/docs/plan/V1_REPORT.md`;
export const AUDIT = `${MAIN}/experiments/w4/history_audit.md`;

/** As evaluate_campaign.py writes it: three decimals. */
const pValue = (p: number | null) => (p === null ? "not defined" : p < 0.001 ? "below 0.001" : p.toFixed(3));

/** Wrong patches are never shown without the fixed issues and the patches submitted. */
function Columns({ tables: { primary, outcomes } }: { tables: Tables }) {
  const rows = [
    { c: "B1" as const, n: primary.tasks, ...primary.conditions.B1 },
    { c: "P" as const, n: primary.tasks, ...primary.conditions.P },
    { c: "B0" as const, n: outcomes.B0.scored, ...outcomes.B0 },
  ];
  return (
    <table className="result">
      <thead>
        <tr>
          <th scope="col">Harness</th>
          <th scope="col">Wrong patches</th>
          <th scope="col">Fixed issues</th>
          <th scope="col">Patches submitted</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ c, n, wrong, resolved, submitted }) => (
          <tr key={c}>
            <th scope="row">{HARNESS[c].name}</th>
            <td>{wrong} of {n}</td>
            <td>{resolved} of {n}</td>
            <td>{submitted} of {n}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** What the git history audit found, and the result without the issues it found something on. */
function Check({ check: { left_out, tasks_left, tables } }: { check: WithoutExposed }) {
  if (left_out.length === 0) {
    return (
      <p id="check">
        No scored attempt was found to have seen the project's real fix in the git history (<a href={AUDIT}>see the audit</a>).
      </p>
    );
  }
  return (
    <div id="check" className="check">
      <h3>Without the issues where an agent may have seen the real fix</h3>
      <p>
        The <a href={AUDIT}>audit of the git history</a> couldn't rule this out for every scored attempt.{" "}
        {plural(left_out.length, "issue")} {left_out.length === 1 ? "is" : "are"} left out here, for all three
        harnesses. {tables ? `${tasks_left} are left.` : "No issue is left, so there is nothing to compare."} The
        result above stays the main one.
      </p>
      {tables && (
        <>
          <Columns tables={tables} />
          <p>The same test on these issues: p = {pValue(tables.primary.p)}.</p>
        </>
      )}
    </div>
  );
}

/** The evaluation's headline. Every number is read from the committed tables; none is worked out here. */
export function Result({ tables, check }: { tables: Tables; check: WithoutExposed }) {
  const { primary, tasks, complete } = tables;
  return (
    <section id="result">
      <h2>The result</h2>
      <p className="lead">{primary.conclusion}</p>
      <Columns tables={tables} />
      <p>
        From {plural(primary.tasks, "GitHub issue")}, with one attempt by each harness.
        {complete < tasks && ` ${tasks} were planned. The others couldn't be completed by every harness.`}{" "}
        Submitting nothing also lowers the number of wrong patches, so read all three columns together.
      </p>
      <p>
        Only B1 submitted a wrong patch on {plural(primary.only_b1_wrong, "issue")}, and only P on{" "}
        {primary.only_p_wrong}. Exact McNemar test, two-sided: p = {pValue(primary.p)}. B0 is a reference and
        isn't part of the test.
      </p>
      <Check check={check} />
      <p><a href={REPORT}>Read the report, with its limits</a></p>
    </section>
  );
}
