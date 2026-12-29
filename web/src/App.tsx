import { useEffect, useState } from "react";
import { AttemptPage } from "./AttemptPage";
import { Overview } from "./Overview";
import type { Attempt, Index, Source } from "./types";
import { useJson } from "./useJson";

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

function Frame({ label, source, children }: {
  label?: string;
  source?: Source;
  children: React.ReactNode;
}) {
  return (
    <>
      {label && (
        <aside className="label" aria-label="About this data">
          <p role="note">{label}</p>
        </aside>
      )}
      <header className="top">
        <a href="#/">DevAgent replay</a>
        <a href={REPO}>Code on GitHub</a>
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

function AttemptRoute({ file, index }: { file: string; index: Index }) {
  const attempt = useJson<Attempt>(`data/${file}`);
  if (attempt.state === "loading") return <Loading />;
  if (attempt.state === "failed") return <Problem text="This attempt couldn't be loaded." />;
  return (
    <Frame label={attempt.data.label} source={attempt.data.source}>
      <AttemptPage attempt={attempt.data} listed={index.attempts} />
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
  const index = useJson<Index>("data/index.json");
  const id = /^#\/attempt\/(.+)$/.exec(hash)?.[1];
  const listed = index.state === "ready" ? index.data.attempts.find((a) => a.attempt_id === id) : undefined;

  useEffect(() => {
    document.title = listed ? `${listed.issue_title} | DevAgent replay` : "DevAgent replay";
  }, [listed]);

  if (index.state === "loading") return <Loading />;
  if (index.state === "failed") return <Problem text="The list of attempts couldn't be loaded." />;
  // Only a listed attempt is fetched, so the address can't point at another file.
  if (listed) return <AttemptRoute file={listed.file} index={index.data} />;
  if (id) return <Problem text="There is no attempt at this address." />;
  return (
    <Frame label={index.data.label} source={index.data.source}>
      <Overview index={index.data} />
    </Frame>
  );
}
