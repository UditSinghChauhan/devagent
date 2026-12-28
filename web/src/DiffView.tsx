import { Component, lazy, Suspense, useMemo, type ReactNode } from "react";
import { parseDiff } from "./diff";

const MonacoDiff = lazy(() => import("./MonacoDiff"));

const Plain = ({ text }: { text: string }) => <pre className="code">{text}</pre>;

/** Shows the patch as text if the editor can't be loaded. */
class Fallback extends Component<{ text: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? <Plain text={this.props.text} /> : this.props.children;
  }
}

const STATUS = { changed: "", added: ", new file", deleted: ", deleted" };

export function DiffView({ diff }: { diff: string }) {
  const files = useMemo(() => parseDiff(diff), [diff]);
  if (!files) return <Plain text={diff} />;
  return (
    <Fallback text={diff}>
      {files.map((file) => (
        <figure key={file.path} className="file">
          <figcaption>
            <code>{file.path}</code>
            {STATUS[file.status]}
          </figcaption>
          <Suspense fallback={<p className="quiet">Loading the diff</p>}>
            <MonacoDiff file={file} />
          </Suspense>
        </figure>
      ))}
    </Fallback>
  );
}
