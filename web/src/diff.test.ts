import { describe, expect, it } from "vitest";
import { parseDiff } from "./diff";
import { attempts } from "./fixtures";

const HEAD = "diff --git a/x.py b/x.py\nindex 1..2 100644\n--- a/x.py\n+++ b/x.py\n";

describe("parseDiff", () => {
  it("rebuilds both sides, with the lines between hunks marked", () => {
    const [file] = parseDiff(
      `${HEAD}@@ -3,2 +3,3 @@ def f():\n a\n-b\n+B\n+C\n@@ -10 +11 @@\n-z\n+Z\n`,
    )!;
    expect(file!.before.text.split("\n")).toEqual([
      "# ⋯ 2 unchanged lines not shown", "a", "b", "# ⋯ 5 unchanged lines not shown", "z",
    ]);
    expect(file!.after.text.split("\n")).toEqual([
      "# ⋯ 2 unchanged lines not shown", "a", "B", "C", "# ⋯ 5 unchanged lines not shown", "Z",
    ]);
    expect(file!.lines.map((l) => `${l.kind} ${l.text}`)).toEqual([
      "gap ⋯ 2 unchanged lines not shown", "same a", "removed b", "added B", "added C",
      "gap ⋯ 5 unchanged lines not shown", "removed z", "added Z",
    ]);
    expect(file!.before.numbers).toEqual(["", "3", "4", "", "10"]);
    expect(file!.after.numbers).toEqual(["", "3", "4", "5", "", "11"]);
  });

  it("gives a new file an empty left side", () => {
    const [file] = parseDiff(
      "diff --git a/n.txt b/n.txt\nnew file mode 100644\nindex 0..1\n--- /dev/null\n+++ b/n.txt\n@@ -0,0 +1,2 @@\n+a\n+b\n\\ No newline at end of file\n",
    )!;
    expect(file).toMatchObject({ path: "n.txt", status: "added" });
    expect(file!.before).toEqual({ text: "", numbers: [] });
    expect(file!.after).toEqual({ text: "a\nb", numbers: ["1", "2"] });
  });

  it("keeps a removed line that starts with dashes", () => {
    const [file] = parseDiff(`${HEAD}@@ -1,2 +1 @@\n--- old\n a\n`)!;
    expect(file!.before.text).toBe("-- old\na");
  });

  it.each([
    ["", "nothing"],
    ["not a diff", "other text"],
    [`${HEAD}@@ -1,3 +1,3 @@\n a\n`, "a hunk that is cut short"],
    ["diff --git a/i.png b/i.png\nBinary files differ\n", "a binary file"],
  ])("returns null for unreadable input: %#", (text) => {
    expect(parseDiff(text)).toBeNull();
  });

  it("reads every patch in the export, with all its changed lines", () => {
    for (const a of attempts()) {
      for (const text of [a.patch.diff, a.pipeline?.patch_before_filter.diff]) {
        if (!text) continue;
        const files = parseDiff(text)!;
        expect(files, a.attempt_id).not.toBeNull();
        const shown = files.flatMap((f) => f.after.text.split("\n"));
        const added = text.split("\n").filter((l) => /^\+(?!\+\+ )/.test(l));
        for (const line of added) expect(shown).toContain(line.slice(1));
      }
    }
  });
});
