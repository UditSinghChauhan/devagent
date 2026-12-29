import { editor } from "monaco-editor/editor";
import "monaco-editor/features/codicon/register";
import "monaco-editor/languages/definitions/python/register";
import EditorWorker from "monaco-editor/editor/editor.worker?worker";
import { useEffect, useRef } from "react";
import type { FileDiff } from "./diff";

self.MonacoEnvironment = { getWorker: () => new EditorWorker() };

// The light theme's comments are too pale on a changed line.
editor.defineTheme("replay", {
  base: "vs",
  inherit: true,
  rules: [{ token: "comment", foreground: "35524a" }],
  colors: {},
});

const MAX_HEIGHT = 640;

export default function MonacoDiff({ file }: { file: FileDiff }) {
  const host = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const node = host.current!;
    const language = file.path.endsWith(".py") ? "python" : "plaintext";
    const original = editor.createModel(file.before.text, language);
    const modified = editor.createModel(file.after.text, language);
    const diff = editor.createDiffEditor(node, {
      theme: "replay",
      readOnly: true,
      automaticLayout: true,
      renderSideBySideInlineBreakpoint: 820,
      scrollBeyondLastLine: false,
      minimap: { enabled: false },
      renderOverviewRuler: false,
      // Linux dims the number of an empty last line, too much to read.
      renderFinalNewline: "on",
      lightbulb: { enabled: editor.ShowLightbulbIconMode.Off },
      fontSize: 13,
      wordWrap: "on",
      // Let the page scroll when the pointer is over the diff.
      scrollbar: { alwaysConsumeMouseWheel: false },
    });
    diff.setModel({ original, modified });
    const left = diff.getOriginalEditor();
    const right = diff.getModifiedEditor();
    left.updateOptions({
      ariaLabel: `${file.path} before the patch`,
      lineNumbers: (n) => file.before.numbers[n - 1] ?? "",
    });
    right.updateOptions({
      ariaLabel: `${file.path} after the patch`,
      lineNumbers: (n) => file.after.numbers[n - 1] ?? "",
    });
    const fit = () => {
      const height = Math.max(left.getContentHeight(), right.getContentHeight());
      node.style.height = `${Math.min(height + 4, MAX_HEIGHT)}px`;
    };
    fit();
    const watching = [left.onDidContentSizeChange(fit), right.onDidContentSizeChange(fit)];
    return () => {
      watching.forEach((w) => w.dispose());
      diff.dispose();
      original.dispose();
      modified.dispose();
    };
  }, [file]);

  return <div ref={host} className={`monaco ${file.status}`} />;
}
