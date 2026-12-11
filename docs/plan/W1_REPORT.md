# Week 1 report: foundation and de-risk

> **Draft.** T7 (harness validation) and T8 (smoke attempt) are still
> running. Sections marked *pending* are filled when they finish. Every
> number below traces to a file in `experiments/w1/`.

## 1. Go/no-go

### G1 provider

*Pending: filled from `experiments/w1/provider_probe.json` and the T8
reliability events.*

### G2 harness

*Pending: agreement count out of 10 from
`experiments/w1/harness_validation.json`.*

### G3 feasibility

**Knowledge cutoff of the evaluation model (`gemini-3.5-flash-lite`): March
2026.**

- Source: the Google DeepMind model card,
  https://deepmind.google/models/model-cards/gemini-3-5-flash-lite/ ("The
  knowledge cutoff date for Gemini 3.5 Flash-Lite is March 2026"). The
  Vertex AI model guide gives the same date:
  https://docs.cloud.google.com/gemini/platform/models/guides/gemini-3-5-flash-lite.md.txt.
- Rule: a task is eligible if `created_at >= 2026-04-01T00:00:00Z` (UTC). A
  timestamp without a zone is read as UTC.
- Dataset: `nebius/SWE-rebench-leaderboard` at revision
  `34d5a58864acf91613740a09ec5d205228dcfa39`, 860 tasks.

**Eligible tasks per monthly split** (`experiments/w1/swe_stats.json`,
`by_split`):

| Split | Rows | Eligible |
|---|---:|---:|
| 2025_01 | 109 | 0 |
| 2025_02 | 76 | 0 |
| 2025_03 | 62 | 0 |
| 2025_04 | 40 | 0 |
| 2025_05 | 40 | 0 |
| 2025_06 | 40 | 0 |
| 2025_07 | 30 | 0 |
| 2025_08 | 52 | 0 |
| 2025_09 | 50 | 0 |
| 2025_10 | 51 | 0 |
| 2025_11 | 47 | 0 |
| 2025_12 | 48 | 0 |
| 2026_01 | 48 | 0 |
| 2026_02 | 57 | 0 |
| 2026_03 | 110 | 64 |
| **test** (union of all) | **860** | **64** |

All 64 eligible tasks come from the `2026_03` split. A split's name marks the
batch it was published in, not the month each task was created.

The plan needs 65 (50 evaluation + at least 15 development). That leaves a
**shortfall of 1**. Eligible counts under other cutoffs
(`eligible_under_other_cutoffs`):

| Cutoff | Eligible from | Eligible |
|---|---|---:|
| 2025-12 | 2026-01-01 | 215 |
| 2026-01 | 2026-02-01 | 167 |
| 2026-02 | 2026-03-01 | 110 |
| **2026-03 (official)** | **2026-04-01** | **64** |
| 2026-04 | 2026-05-01 | 21 |

Two eligible tasks fall within 14 hours of the boundary. 20 of the 64 carry an
`interface` field (see section 5).

**Draft pools** (`experiments/w1/swe_pools_draft.json`, seed 0, manifest
hash `sha256:96beb5d326bfc2d48d01e2007126aeff5fcb1212b8995869e64f75826d670012`,
status `draft`):

| Pool | Size |
|---|---:|
| Evaluation | 50 (batch A 30, batch B 20) |
| Development | 14 (plan minimum: 15) |
| Total | 64 |

The evaluation pool is filled first, so the shortfall falls on development.
These pools were built with `--allow-shortfall` and stay drafts until the
owner decides (section 5). Tasks that fail T7 validation are excluded, and
replacements come only from the next positions of the seeded draw order
(`docs/DECISIONS.md`, 2026-12-12).

*Pending: calls, tokens and time for the smoke attempt (T8); disk per task
(T7).*

## 2. Projection

*Pending: needs the T8 calls per task.*

## 3. What was done

*Pending.*

## 4. Deviations from the brief

- `install_config.test_cmd` and `old_test_cmd` are evaluation-only. The brief
  lists `install_config` as public, but `test_cmd` names test-patch files in
  330 of 860 rows (`swe_stats.json`, `install_config_audit`). See
  `docs/DECISIONS.md`, 2026-12-11.

*More pending.*

## 5. Decisions needed from the owner

- **Eligible shortfall (64 < 65).** The options and their counts are in G3
  above and in `docs/DECISIONS.md` (2026-12-11, evaluation-model cutoff).
  Nothing was extended.
- **The `interface` field.** The facts (field name, 20 of 64 eligible, what
  the official leaderboard shows the agent) are in `docs/DECISIONS.md`,
  2026-12-12, "Open question: the SWE-rebench `interface` field". No
  decision has been made.

*More pending.*

## 6. Risks discovered

*Pending.*
