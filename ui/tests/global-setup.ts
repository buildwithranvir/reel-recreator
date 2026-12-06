import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// Builds the synthetic reel (known cuts/captions/beats/speech) once. (Each run gets a fresh job DB: see playwright.config.ts.)
export default function globalSetup() {
  const root = path.resolve(__dirname, "..", "..");
  const work = path.join(root, ".scratch", "e2e");
  fs.mkdirSync(work, { recursive: true });
  // start from no outputs: a re-run of the same video keeps its saved review corrections (by design)
  fs.rmSync(path.join(work, "out"), { recursive: true, force: true });
  const reel = path.join(work, "synthetic_reel.mp4");
  if (!fs.existsSync(reel)) {
    execFileSync(
      "uv",
      ["run", "--no-sync", "python", "-c",
        `import sys; sys.path.insert(0, 'tests'); from pathlib import Path; from synth import make_reel; make_reel(Path(r'${reel}'))`],
      { cwd: root, stdio: "inherit" },
    );
  }
  process.env.E2E_REEL = reel;
}
