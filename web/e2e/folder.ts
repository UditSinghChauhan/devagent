import { existsSync } from "node:fs";

/** The build with an evaluation in it: the real one, once it exists. */
export const FOLDER = existsSync("dist/data/evaluation/index.json") ? "dist" : "dist-invented";
