import type { Tables } from "./types";
import { HARNESS, plural } from "./words";

export const REPORT = "https://github.com/UditSinghChauhan/devagent/blob/main/docs/plan/V1_REPORT.md";

/** As evaluate_campaign.py writes it: three decimals. */
const pValue = (p: number | null) => (p === null ? "not defined" : p < 0.001 ? "below 0.001" : p.toFixed(3));

/** The evaluation's headline. Every number is read from eval_tables.json; none is worked out here. */
export function Result({ tables }: { tables: Tables }) {
  const { primary, outcomes, tasks, complete } = tables;
  const rows = [
    { c: "B1" as const, n: primary.tasks, ...primary.conditions.B1 },
    { c: "P" as const, n: primary.tasks, ...primary.conditions.P },
    { c: "B0" as const, n: outcomes.B0.scored, ...outcomes.B0 },
  ];
  return (
    <section id="result">
      <h2>The result</h2>
      <p className="lead">{primary.conclusion}</p>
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
      <p><a href={REPORT}>Read the report, with its limits</a></p>
    </section>
  );
}
