// A unified diff, rebuilt as the two texts that Monaco compares.
//
// The records hold only the patch's hunks. Each side is made of its hunks' lines, and a marker
// line, the same on both sides, stands for the unchanged lines between two hunks. It starts with
// "#" so that Monaco colours it as a Python comment. `lines` is the same diff in one column, for
// narrow screens.

export interface Side {
  text: string;
  /** The line number to show for each line; "" for a marker. */
  numbers: string[];
}

export interface Line {
  kind: "same" | "added" | "removed" | "gap";
  text: string;
}

export interface FileDiff {
  path: string;
  status: "changed" | "added" | "deleted";
  before: Side;
  after: Side;
  lines: Line[];
}

const HUNK = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/;

const marker = (n: number) => `# ⋯ ${n} unchanged line${n === 1 ? "" : "s"} not shown`;

/** The files of a diff, or null if any part of it can't be read. */
export function parseDiff(diff: string): FileDiff[] | null {
  const lines = diff.replace(/\n$/, "").split("\n");
  const files: FileDiff[] = [];
  let i = 0;
  while (i < lines.length) {
    const head = /^diff --git a\/(.+) b\/(.+)$/.exec(lines[i++]!);
    if (!head) return null;
    let status: FileDiff["status"] = "changed";
    while (i < lines.length && !lines[i]!.startsWith("@@") && !lines[i]!.startsWith("diff --git ")) {
      if (lines[i]!.startsWith("new file")) status = "added";
      if (lines[i]!.startsWith("deleted file")) status = "deleted";
      if (/^(GIT binary patch|Binary files)/.test(lines[i]!)) return null;
      i++;
    }
    const before: string[] = [];
    const after: string[] = [];
    const beforeNumbers: string[] = [];
    const afterNumbers: string[] = [];
    const column: Line[] = [];
    let nextOld = 1;
    while (i < lines.length && lines[i]!.startsWith("@@")) {
      const at = HUNK.exec(lines[i++]!);
      if (!at) return null;
      let oldLeft = Number(at[2] ?? 1);
      let newLeft = Number(at[4] ?? 1);
      // An empty side counts from the line before it.
      let oldLine = Number(at[1]) + (oldLeft === 0 ? 1 : 0);
      let newLine = Number(at[3]) + (newLeft === 0 ? 1 : 0);
      if (status === "changed" && oldLine > nextOld) {
        const gap = marker(oldLine - nextOld);
        before.push(gap);
        after.push(gap);
        column.push({ kind: "gap", text: gap.slice(2) });
        beforeNumbers.push("");
        afterNumbers.push("");
      }
      while (oldLeft > 0 || newLeft > 0) {
        const line = lines[i++];
        if (line === undefined) return null;
        const kind = line[0] ?? " ";
        const text = line.slice(1);
        if (kind === "\\") continue;
        if (kind !== " " && kind !== "-" && kind !== "+") return null;
        column.push({ kind: kind === "+" ? "added" : kind === "-" ? "removed" : "same", text });
        if (kind !== "+") {
          before.push(text);
          beforeNumbers.push(String(oldLine++));
          oldLeft--;
        }
        if (kind !== "-") {
          after.push(text);
          afterNumbers.push(String(newLine++));
          newLeft--;
        }
      }
      if (oldLeft < 0 || newLeft < 0) return null;
      if (lines[i]?.startsWith("\\")) i++;
      nextOld = oldLine;
    }
    files.push({
      path: status === "deleted" ? head[1]! : head[2]!,
      status,
      before: { text: before.join("\n"), numbers: beforeNumbers },
      after: { text: after.join("\n"), numbers: afterNumbers },
      lines: column,
    });
  }
  return files.length ? files : null;
}
