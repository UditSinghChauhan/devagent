import type { Outcome } from "./types";

export const Mark = ({ outcome, children }: { outcome: Outcome; children: React.ReactNode }) => (
  <span className={`mark ${outcome}`}>{children}</span>
);
