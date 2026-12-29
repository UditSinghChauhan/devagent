import { Component, lazy, Suspense, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { parseDiff, type FileDiff } from "./diff";

const MonacoDiff = lazy(() => import("./MonacoDiff"));

/** Where two columns fit. styles.css has the same width. */
const WIDE = "(min-width: 820px)";

function useWide(): boolean {
  return useSyncExternalStore(
    (changed) => {
      const query = matchMedia(WIDE);
      query.addEventListener("change", changed);
      return () => query.removeEventListener("change", changed);
    },
    () => matchMedia(WIDE).matches,
  );
}

const SIGN = { same: " ", added: "+", removed: "-", gap: "" };

const PlainDiff = ({ file }: { file: FileDiff }) => (
  <pre className="plain">
    {file.lines.map((line, i) => (
      <span key={i} className={`line ${line.kind}`}>
        <span className="sign">{SIGN[line.kind]}</span>
        <span>{line.text || " "}</span>
      </span>
    ))}
  </pre>
);

/** Renders its children once they are about to be scrolled into view. */
function WhenNear({ height, children }: { height: number; children: ReactNode }) {
  const place = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    if (near) return;
    const observer = new IntersectionObserver(
      (entries) => entries.some((e) => e.isIntersecting) && setNear(true),
      { rootMargin: "400px" },
    );
    observer.observe(place.current!);
    return () => observer.disconnect();
  }, [near]);
  return near ? children : <div ref={place} style={{ height }} />;
}

/** Shows the patch as text if the editor can't be loaded. */
class Fallback extends Component<{ instead: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? this.props.instead : this.props.children;
  }
}

const STATUS = { changed: "", added: ", new file", deleted: ", deleted" };

export function DiffView({ diff }: { diff: string }) {
  const files = useMemo(() => parseDiff(diff), [diff]);
  const wide = useWide();
  if (!files) return <pre className="code">{diff}</pre>;
  return files.map((file) => {
    const plain = <PlainDiff file={file} />;
    // Close to the editor's own height, so little moves when it loads.
    const height = Math.min(file.lines.length * 19 + 4, 640);
    return (
      <figure key={file.path} className="file">
        <figcaption>
          <code>{file.path}</code>
          {STATUS[file.status]}
        </figcaption>
        {wide ? (
          <WhenNear height={height}>
            <Fallback instead={plain}>
              <Suspense fallback={<p className="quiet" style={{ height }}>Loading the diff</p>}>
                <MonacoDiff file={file} />
              </Suspense>
            </Fallback>
          </WhenNear>
        ) : (
          plain
        )}
      </figure>
    );
  });
}
