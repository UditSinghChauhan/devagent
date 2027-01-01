# Script for the 90-second video

> **DRAFT, written on 2 Jan 2027, before any result was known.** Only `[RESULT]` and the choice of
> closing depend on the result. Everything else stays as it is, whatever the result.

About 2.4 words a second. Udit speaks. The screen shows the live site, at 1280 by 720.

## The script

| Time | On screen | Udit says |
|---|---|---|
| 0:00–0:10 | The site's first page: the headline "Can a coding agent tell when its own patch is wrong?" | AI coding agents can write a patch for a real bug. But can they tell when their own patch is wrong? I tested that. |
| 0:10–0:28 | The [django-guardian replay](https://uditsinghchauhan.github.io/devagent/#/attempt/django-guardian__django-guardian-904__P__1). The yellow label stays in view. At 0:16 the issue's title, at 0:19 the line of ticks, at 0:23 the Test Generator's steps | This is a replay from development, not a result. The issue: django-guardian crashes on an empty list. Each tick is one call to the model. One role finds the code. The next writes a test that fails because of the bug. |
| 0:28–0:44 | The same page, "The test and the gate". At 0:28 the test and "On the original code it fails". At 0:36 "The gate let the patch through." | Only then does it write a patch, and that patch must pass a gate. The new test has to pass, and related tests must not break. Here, the gate opens. Without a valid test, the pipeline submits nothing. |
| 0:44–1:04 | The evaluation's page, "The result": all three columns in view | I fixed the analysis before the run: thirty GitHub issues, one model, a plain agent against this pipeline. [RESULT] |
| 1:04–1:22 | The report, "Limits" | Closing A or B: what it means, and one honest limit |
| 1:22–1:30 | The site's address and the repository's address, as text | You can replay every attempt yourself. The code, the data and the full report are on GitHub. |

## [RESULT]

Fill in the numbers from `experiments/w4/eval_tables.md`. Say all six: wrong patches
never stand alone, because submitting nothing also lowers them.

> The plain agent submitted [B1 submitted] patches: [B1 wrong] were wrong, and [B1 resolved] fixed the
> issue. The pipeline submitted [P submitted]: [P wrong] wrong, [P resolved] fixed.

If tasks were declared incomplete, change "thirty" to the number in the table.

## Closing A: a difference was shown

Use it only if the primary test gives p < 0.05. Say the one line that the
[pre-registration](PREREGISTRATION.md) (section 6) gives for the result:

| Result | Line |
|---|---|
| P has fewer wrong patches, and resolves at least as many | So the pipeline submits fewer wrong patches, and fixes at least as many issues. |
| P has fewer wrong patches, and resolves fewer | So the pipeline trades correct patches for fewer wrong ones. |
| P has more wrong patches | So the pipeline submits more wrong patches. |

Then, in every case:

> One honest limit: these are small Python fixes, with one model and one attempt each. Larger changes
> could turn out differently.

## Closing B: no difference was shown

Use it if p is 0.05 or more, or not defined, whichever number is lower.

> So the test shows no difference. That doesn't mean they are equal. One honest limit: thirty issues can
> only show a large difference. A real gap of twenty-five points would be missed nearly half the time.

## If the audit found an exposed attempt

Keep the part below the result in the picture, and say this instead of the limit in closing A or B:

> One honest limit: on [number] issues, an agent may have seen the real fix. The site shows the result
> without them too.

If the result without them leads to another conclusion, say that as well, and make the video longer.

## Before recording

- The evaluation is deployed, and the numbers on the screen are the ones Udit says.
- The replay is a development run that went well. That is why Udit says "not a result", and why the label
  must stay in the picture.
- Don't scroll past the result to the list of issues.
- Read it aloud once with a clock. If it runs over, cut from 0:10–0:28 first, never from the result or the
  limit.
- Add captions. Put the links in the description too: the site, the repository and the report.
