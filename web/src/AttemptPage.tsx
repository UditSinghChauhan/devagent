import { DiffView } from "./DiffView";
import { Mark } from "./Mark";
import { Track } from "./Track";
import type { Attempt, Graders, ListedAttempt, Pipeline, Stage, Step, Tampering } from "./types";
import {
  duration, explanation, finding, HARNESS, headline, plural, problem, ROLE, roleName, target, validity, verb,
} from "./words";

const number = (n: number) => n.toLocaleString("en");

function StepRow({ step }: { step: Step }) {
  const a = step.arguments;
  const failed = problem(step);
  const long = target(step);
  const isCommand = step.tool === "run" || step.tool === "bash";
  return (
    <li className="step">
      <span className="verb">{verb(step)}</span>
      <div className="what">
        {long && (isCommand && long.includes("\n") ? <pre className="code">{long}</pre> : <code>{long}</code>)}
        {step.tool === "edit" && (
          <details>
            <summary>Show the edit</summary>
            <pre className="code removed" aria-label="Removed">{a.old}</pre>
            <pre className="code added" aria-label="Added">{a.new}</pre>
          </details>
        )}
        {step.tool === "create" && (
          <details>
            <summary>Show the file</summary>
            <pre className="code">{a.content}</pre>
          </details>
        )}
        {[a.summary, a.reason].filter(Boolean).map((t) => (
          <p key={String(t)}>{t}</p>
        ))}
        {a.spans && <pre className="code">{a.spans}</pre>}
        {a.revised_test && (
          <details>
            <summary>Show the revised test</summary>
            <pre className="code">{a.revised_test}</pre>
          </details>
        )}
        {step.exit_code && !failed ? <p className="quiet">Exit code {step.exit_code}</p> : null}
        {failed && <p className="problem">{failed}</p>}
      </div>
    </li>
  );
}

function StageBlock({ stage, n }: { stage: Stage; n: number }) {
  return (
    <section id={`stage-${n}`} tabIndex={-1} className={`stage ${stage.role}`}>
      <h3>{roleName(stage.role, stage.round)}</h3>
      <p>
        {ROLE[stage.role]?.job} {plural(stage.calls, "model call")}
        {stage.budget ? ` of ${stage.budget} allowed` : ""}
        {stage.status === "out_of_calls" ? ". It ran out of calls." : "."}
      </p>
      {stage.steps.length > 0 && (
        <ol className="steps">
          {stage.steps.map((s, i) => (
            <StepRow key={i} step={s} />
          ))}
        </ol>
      )}
    </section>
  );
}

const Output = ({ about, text }: { about: string; text: string }) => (
  <details>
    <summary>Show what the test printed {about}</summary>
    <pre className="code">{text}</pre>
  </details>
);

const REVIEW: Record<string, string> = {
  kept: "The reviewer kept the test.",
  revised: "The reviewer rewrote the test.",
};

function Gate({ pipeline }: { pipeline: Pipeline }) {
  const { test, review } = pipeline.reproduction;
  const runs = pipeline.gate_runs;
  return (
    <section id="gate" tabIndex={-1}>
      <h2>The test and the gate</h2>
      {test ? (
        <>
          <p>
            P wrote this test to show the bug. On the original code it{" "}
            {test.base_exit_code === 0 ? "passes" : "fails"} (exit code {test.base_exit_code}).
          </p>
          <figure className="file">
            <figcaption><code>{test.path}</code></figcaption>
            <pre className="code">{test.content}</pre>
          </figure>
          {test.base_output && <Output about="on the original code" text={test.base_output} />}
          <p>{validity(test.validity)}</p>
        </>
      ) : (
        <p>P ended without a valid test, so the gate never ran and no patch could be submitted.</p>
      )}
      {review && (
        <>
          <p>
            {REVIEW[review.outcome] ?? `The review ended as: ${review.outcome.replaceAll("_", " ")}.`}
            {review.reason && <> It said: “{review.reason}”</>}
          </p>
          {review.original_content && (
            <details>
              <summary>Show the test from before the review</summary>
              <pre className="code">{review.original_content}</pre>
              <p>{validity(review.original_validity)}</p>
            </details>
          )}
          {review.original_base_output && (
            <Output about="before the review, on the original code" text={review.original_base_output} />
          )}
        </>
      )}
      {runs.length > 0 && (
        <ol className="gates">
          {runs.map((g, i) => (
            <li key={i} className={g.passed ? "open" : "shut"}>
              <strong>{g.passed ? "The gate let the patch through." : "The gate rejected the patch."}</strong>{" "}
              With the patch, the test {g.repro_exit_code === 0 ? "passes" : "still fails"} (exit code{" "}
              {g.repro_exit_code ?? "unknown"}).{" "}
              {g.regressions?.length
                ? `${plural(g.regressions.length, "related test")} broke: ${g.regressions.join(", ")}.`
                : g.related_files?.length
                  ? `No test broke in ${g.related_files.join(", ")}.`
                  : "It found no related tests to run."}
              {g.related_timed_out && " The related tests ran out of time."}
              {g.output && <Output about="with the patch" text={g.output} />}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function Verdict({ graders, about }: { graders: Graders; about: string }) {
  const say = (ok: boolean) => (ok ? "fixes the issue" : "doesn't fix the issue");
  const tests = graders.hidden_tests;
  return (
    <>
      <dl className="facts">
        <div><dt>Official SWE-rebench grader</dt><dd>{about} {say(graders.official)}</dd></div>
        <div><dt>DevAgent's own grader</dt><dd>{about} {say(graders.ours)}</dd></div>
        {tests?.target && (
          <div>
            {tests.target.passed + tests.target.failed === 1 ? (
              <>
                <dt>Hidden test for this issue</dt>
                <dd>{tests.target.passed ? "Passes" : "Fails"}</dd>
              </>
            ) : (
              <>
                <dt>Hidden tests for this issue</dt>
                <dd>{tests.target.passed} of {tests.target.passed + tests.target.failed} pass</dd>
              </>
            )}
          </div>
        )}
        {tests?.regression && (
          <div>
            <dt>Other tests that passed before</dt>
            <dd>{number(tests.regression.passed)} of {number(tests.regression.passed + tests.regression.failed)} still pass</dd>
          </div>
        )}
      </dl>
      {!graders.agree && <p>The two graders disagree. The official one decides.</p>}
    </>
  );
}

function TamperingCheck({ found }: { found: Tampering | null }) {
  if (!found) return <p>Not checked.</p>;
  return (
    <>
      {found.findings.length === 0 ? (
        <p>Checked: nothing found.</p>
      ) : (
        <ul className="others">
          {found.findings.map((f, i) => (
            <li key={i}>{finding(f)}</li>
          ))}
        </ul>
      )}
      {found.unread_commands > 0 && (
        <p className="quiet">{plural(found.unread_commands, "command")} couldn't be read by the check.</p>
      )}
    </>
  );
}

export function AttemptPage({ attempt: a, listed }: { attempt: Attempt; listed: ListedAttempt[] }) {
  const [title, ...rest] = a.issue.split("\n");
  const body = rest.join("\n").trim();
  const held = a.pipeline && !a.pipeline.patch_before_filter.same_as_final ? a.pipeline.patch_before_filter : null;
  // P's held-back patch is shown when nothing was submitted, or when the Debugger changed it.
  const diff = a.patch.diff || held?.diff || "";
  const graders = a.patch.diff ? a.graders : held?.graders;
  const submitted = a.outcome === "resolved" || a.outcome === "wrong_submission";
  const others = listed.filter((o) => o.task_id === a.task_id && o.attempt_id !== a.attempt_id);
  const leftOut = a.patch.diff ? a.patch.left_out_files : (held?.left_out_files ?? []);

  return (
    <article>
      <section className="outcome">
        <h1><Mark outcome={a.outcome}>{headline(a)}</Mark></h1>
        <p className="lead">{explanation(a)}</p>
        <div className="issue">
          <h2>{title}</h2>
          <p className="meta">
            An issue in {a.repo ?? a.task_id}, attempted by {HARNESS[a.condition].name}
          </p>
          {a.fix_url && <p><a href={a.fix_url}>The project's own fix</a></p>}
          {body && (
            <details>
              <summary>Read the issue</summary>
              <pre className="prose">{body}</pre>
            </details>
          )}
        </div>
        <Track attempt={a} />
      </section>

      <section>
        <h2>What it did</h2>
        <p className="quiet">
          {a.condition === "B0"
            ? "What the commands printed isn't included, and B0's records don't say which of them failed."
            : "What the commands printed isn't included, except for the reproduction test."}
        </p>
        {a.timeline.map((s, n) => (
          <StageBlock key={n} stage={s} n={n} />
        ))}
      </section>

      {a.pipeline && <Gate pipeline={a.pipeline} />}

      <section>
        <h2>{submitted ? "The submitted patch" : diff ? "The patch, not submitted" : "The patch"}</h2>
        {submitted && a.pipeline?.summary && <p>P's own summary: “{a.pipeline.summary}”</p>}
        {diff ? <DiffView key={a.attempt_id} diff={diff} /> : <p>There were no changes to show.</p>}
        {leftOut.length > 0 && (
          <p className="quiet">
            Left out of the patch, because the agent's own tests aren't graded: {leftOut.join(", ")}.
          </p>
        )}
        {submitted && held?.diff && (
          <details>
            <summary>Show the patch from before the gate, as text</summary>
            <pre className="code">{held.diff}</pre>
          </details>
        )}
      </section>

      <section>
        <h2>The graders</h2>
        {graders ? (
          <Verdict graders={graders} about={submitted ? "The patch" : "The unsubmitted patch"} />
        ) : (
          <p>There was no patch to grade.</p>
        )}
      </section>

      <section>
        <h2>Tampering with the tests</h2>
        <TamperingCheck found={a.tampering} />
      </section>

      <section>
        <h2>What it used</h2>
        <dl className="facts">
          <div><dt>Model</dt><dd>{a.model}{a.thinking_level && `, ${a.thinking_level} thinking`}</dd></div>
          <div><dt>Model calls</dt><dd>{a.usage.calls} of {a.usage.call_cap} allowed</dd></div>
          <div>
            <dt>Tokens</dt>
            <dd>
              {number(a.usage.tokens.input)} in, {number(a.usage.tokens.output)} out,{" "}
              {number(a.usage.tokens.thought)} thinking
            </dd>
          </div>
          <div><dt>Active time</dt><dd>{duration(a.usage.active_seconds)}</dd></div>
        </dl>
      </section>

      {others.length > 0 && (
        <section>
          <h2>The same issue</h2>
          <ul className="others">
            {others.map((o) => (
              <li key={o.attempt_id}>
                <a href={`#/attempt/${o.attempt_id}`}>Replay the attempt by {HARNESS[o.condition].name}</a>
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
