import { useEffect, useState } from "react";
import { AttemptPage } from "./AttemptPage";
import { Overview } from "./Overview";
import type { Attempt, DataSet, Index, SetName } from "./types";
import { useJson, useSets } from "./useJson";

const REPO = "https://github.com/UditSinghChauhan/devagent";

function useHash(): string {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const changed = () => {
      setHash(location.hash);
      scrollTo(0, 0);
    };
    addEventListener("hashchange", changed);
    return () => removeEventListener("hashchange", changed);
  }, []);
  return hash;
}

const SETS: Record<SetName, string> = { evaluation: "Evaluation", development: "Development replays" };

/** `about`: the data that is shown. `sets`: every set, for the links between them. */
function Frame({ about, name, sets = [], children }: {
  about?: Pick<Index, "kind" | "label" | "invented" | "source">;
  name?: SetName;
  sets?: DataSet[];
  children: React.ReactNode;
}) {
  const source = about?.source;
  return (
    <>
      {about && (
        <aside
          className={about.kind === "evaluation" && !about.invented ? "label plain-label" : "label"}
          aria-label="About this data"
        >
          <p role="note">{about.label}</p>
        </aside>
      )}
      <header className="top">
        <a href="#/">DevAgent replay</a>
        <nav aria-label="Site">
          {sets.length > 1 && sets.map((s) => (
            <a key={s.name} href={`#/${s.name}`} aria-current={s.name === name ? "true" : undefined}>{SETS[s.name]}</a>
          ))}
          <a href={REPO}>Code on GitHub</a>
        </nav>
      </header>
      <main>{children}</main>
      {source && (
        <footer>
          <p>
            Replayed from{" "}
            <a href={`${REPO}/blob/${source.commit}/${source.records}`}>{source.records}</a> at commit{" "}
            <code>{source.commit.slice(0, 7)}</code>. Issue texts are from{" "}
            <a href={`https://huggingface.co/datasets/${source.dataset.name}/tree/${source.dataset.revision}`}>
              {source.dataset.name}
            </a>
            , licensed under <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.
          </p>
        </footer>
      )}
    </>
  );
}

const Loading = () => <Frame><p className="quiet">Loading</p></Frame>;

function AttemptRoute({ file, set, sets }: { file: string; set: DataSet; sets: DataSet[] }) {
  const attempt = useJson<Attempt>(`data/${set.name}/${file}`);
  if (attempt.state === "loading") return <Loading />;
  if (attempt.state === "failed") return <Problem text="This attempt couldn't be loaded." />;
  return (
    <Frame about={attempt.data} name={set.name} sets={sets}>
      <AttemptPage attempt={attempt.data} listed={set.index.attempts} />
    </Frame>
  );
}

const Problem = ({ text }: { text: string }) => (
  <Frame>
    <h1>{text}</h1>
    <p>
      Reload the page, or go back to <a href="#/">all attempts</a>.
    </p>
  </Frame>
);

export function App() {
  const hash = useHash();
  const loaded = useSets();
  const sets = loaded.state === "ready" ? loaded.data : [];
  const id = /^#\/attempt\/(.+)$/.exec(hash)?.[1];
  const wanted = /^#\/(evaluation|development)$/.exec(hash)?.[1];
  const of = sets.find((s) => s.index.attempts.some((a) => a.attempt_id === id));
  const listed = of?.index.attempts.find((a) => a.attempt_id === id);

  useEffect(() => {
    document.title = listed ? `${listed.issue_title} | DevAgent replay` : "DevAgent replay";
  }, [listed]);

  if (loaded.state === "loading") return <Loading />;
  if (loaded.state === "failed") return <Problem text="The list of attempts couldn't be loaded." />;
  // Only a listed attempt is fetched, so the address can't point at another file.
  if (of && listed) return <AttemptRoute file={listed.file} set={of} sets={sets} />;
  if (id) return <Problem text="There is no attempt at this address." />;
  // The first set is the evaluation, once there is one.
  const set = wanted ? sets.find((s) => s.name === wanted) : sets[0];
  if (!set) return <Problem text="The evaluation isn't published yet." />;
  return (
    <Frame about={set.index} name={set.name} sets={sets}>
      <Overview key={set.name} set={set} />
    </Frame>
  );
}
