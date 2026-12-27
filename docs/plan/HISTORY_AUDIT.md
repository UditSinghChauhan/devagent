# Git history audit: could an agent have read the fix?

**Written on 27 Dec 2026, during the main run (`w4-eval-a`) and before any table was made.** It
adds to the [pre-registration](PREREGISTRATION.md) and changes nothing in it. When this was written,
no image and no exec log of the main run had been inspected for it.

## The risk

Each task image holds the project's repository, with its `.git` directory. If that directory also
holds commits made after the task's base commit, an agent could read the real fix from them, even
without a network. Whether the images hold such commits has not been checked.

**Known so far:** none of the 99 recorded week 2 and 3 attempts ran `git log`, `show`, `branch`,
`tag`, `reflog` or `cat-file`. The count comes from the tool calls in the committed week 2 and 3
records. A separate search of the commands in those attempts' exec logs, on 27 Dec, found the same.
Neither says anything about the main run.

## What will be done

Both checks start only after the main run is finished, and neither uses a model.

1. **The images.** For each of batch A's 30 images, list every commit in `.git` that isn't an
   ancestor of the task's base commit, unreachable objects included. Each is marked as a later
   upstream commit or a setup commit, as defined below.
2. **The attempts.** Scan every command and every output in the exec logs of all attempts,
   superseded ones too.

## What counts as exposed

**An attempt is "exposed"** if any output showed a later upstream commit, or content from one.

- **"Later upstream commit"** means a commit already in the image before the attempt that isn't an
  ancestor of the base commit and holds upstream project changes.
- **Not counted:** commits and stashes the agent made itself, and commits made only to set up the
  image. Any setup commits found are listed, so a reader can check them.
- **Content counts only if the output came from reading git history or objects.** A similar fix that
  the agent wrote itself is not exposure.
- **If a case is unclear,** it counts as exposed and is listed.
- **No verdict is used** to decide what counts as exposed.

This definition was clarified on 27 Dec 2026, before any table and before any image or exec log of
the main run was inspected.

## What will be reported

- **Both counts, per condition (B0, B1 and P), whatever they are:** the tasks whose image holds later
  upstream commits, and the exposed attempts. The images are the same for all three conditions, so the first
  count is too.
- **The registered primary result stays primary.**
- **If any scored attempt is exposed,** every table is also shown without the tasks of the exposed
  scored attempts. Those tasks are left out for all three conditions.
