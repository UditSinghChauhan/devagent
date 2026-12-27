# W3 T3 validation report

Generated 2026-12-18T05:33:24+00:00. No model, agent or prompt was involved. Rule: docs/DECISIONS.md, 2026-12-17, "T3 validation".

## development

3 valid, 1 invalid, 0 not yet classified (infrastructure error), of 4 validated so far (of 4 in the pool).

| # | Task | Status | Reason | Gold s (ours) | Gold s (official) | Image GB | Kept |
|---|---|---|---|---|---|---|---|
| 1 | `reframe-hpc__reframe-3660_interface` | invalid | gold_unresolved: ours gold-1; gold_unresolved: ours gold-2; gold_unresolved: ours gold-3; graders_disagree: gold-1; graders_disagree: gold-2; graders_disagree: gold-3 | [27.51, 8.83, 11.83] | [45.89, 48.94, 42.51] | 5.02 | no |
| 2 | `tobymao__sqlglot-7479` | valid |  | [8.43, 2.84, 2.2] | [26.66, 21.27, 23.24] | 4.93 | no |
| 3 | `pyinfra-dev__pyinfra-1665` | valid |  | [8.52, 1.66, 1.58] | [23.93, 20.9, 21.11] | 4.63 | no |
| 4 | `pipecat-ai__pipecat-4283` | valid |  | [11.33, 9.76, 6.69] | [30.07, 28.51, 26.48] | 6.63 | no |

## evaluation

16 valid, 3 invalid, 1 not yet classified (infrastructure error), of 20 validated so far (of 50 in the pool).

| # | Task | Status | Reason | Gold s (ours) | Gold s (official) | Image GB | Kept |
|---|---|---|---|---|---|---|---|
| 1 | `databricks__dbt-databricks-1428` | valid |  | [17.78, 10.49, 15.03] | [34.49, 34.19, 33.78] | 5.32 | yes |
| 2 | `pdm-project__pdm-3759` | invalid | gold_unresolved: ours gold-1; gold_unresolved: ours gold-2; gold_unresolved: ours gold-3; graders_disagree: gold-1; graders_disagree: gold-2; graders_disagree: gold-3 | [27.93, 73.2, 27.88] | [60.07, 78.49, 46.43] | 4.56 | no |
| 3 | `meltano__meltano-9950` | valid |  | [11.38, 5.95, 4.08] | [32.53, 24.97, 25.91] | 5.37 | yes |
| 4 | `zarr-developers__virtualizarr-979` | valid |  | [22.18, 6.38, 4.15] | [35.41, 35.71, 26.64] | 5.45 | yes |
| 5 | `copier-org__copier-2646` | valid |  | [28.55, 17.25, 13.98] | [36.94, 29.46, 29.33] | 4.53 | yes |
| 6 | `agentscope-ai__qwenpaw-3278` | valid |  | [16.04, 6.6, 5.48] | [34.4, 28.24, 33.65] | 6.85 | yes |
| 7 | `azure-samples__azure-search-openai-demo-3025` | invalid | gold_unresolved: ours gold-1; gold_unresolved: ours gold-2; gold_unresolved: ours gold-3; graders_disagree: gold-1; graders_disagree: gold-2; graders_disagree: gold-3 | [7.19, 4.07, 6.46] | [55.47, 58.54, 57.27] | 6.22 | no |
| 8 | `agronholm__anyio-1134` | valid |  | [11.9, 59.75, 9.8] | [41.09, 56.81, 30.54] | 4.54 | yes |
| 9 | `nesquena__hermes-webui-2056` | valid |  | [7.66, 3.47, 4.93] | [29.35, 33.75, 31.22] | 4.51 | yes |
| 10 | `nesquena__hermes-webui-330_interface` | valid |  | [4.43, 2.49, 1.91] | [28.42, 22.33, 23.34] | 4.46 | yes |
| 11 | `geopython__pygeoapi-2338` | invalid | gold_unresolved: ours gold-1; gold_unresolved: official gold-1; gold_unresolved: ours gold-2; gold_unresolved: ours gold-3; graders_disagree: gold-2; graders_disagree: gold-3 | [14.01, 2.99, 2.98] | [27.92, 22.58, 22.4] | 7.62 | no |
| 12 | `python-scim__scim2-models-139_interface` | valid |  | [4.81, 1.43, 1.61] | [22.09, 21.17, 22.82] | 4.92 | yes |
| 13 | `schemathesis__schemathesis-3933` | valid |  | [22.44, 12.46, 14.91] | [37.32, 34.9, 35.95] | 4.93 | yes |
| 14 | `graphistry__pygraphistry-1107_interface` | valid |  | [12.97, 5.15, 16.04] | [35.27, 41.23, 43.48] | 5.39 | yes |
| 15 | `apache__iceberg-python-3295` | valid |  | [6.16, 2.44, 2.82] | [28.41, 24.46, 24.4] | 5.81 | yes |
| 16 | `pypa__build-1027` | valid |  | [9.0, 3.56, 2.81] | [28.73, 24.89, 23.97] | 4.63 | yes |
| 17 | `beever-ai__beever-atlas-102` | valid |  | [13.25, 20.95, 6.83] | [38.31, 39.55, 29.44] | 6.47 | yes |
| 18 | `pennylaneai__pennylane-9298` | valid |  | [5.68, 4.66, 3.53] | [27.12, 24.25, 23.75] | 5.64 | yes |
| 19 | `agronholm__anyio-1121` | valid |  | [9.79, 7.33, 7.49] | [28.01, 26.75, 27.59] | 4.54 | yes |
| 20 | `keras-team__keras-22642` | error | infrastructure (amendment 2026-12-18, from the log): the pull failed on a transport error, then the next infrastructure check failed: DNS cannot resolve registry-1.docker.io: [Errno -3] Temporary failure in name resolution |  |  | 0.00 | no |
| 21 | `python-wheel-build__fromager-1124` | pending | | | | | |
| 22 | `python-wheel-build__fromager-1106` | pending | | | | | |
| 23 | `pallets-eco__wtforms-892_interface` | pending | | | | | |
| 24 | `microsoft__qcodes-8039` | pending | | | | | |
| 25 | `line__line-bot-sdk-python-981_interface` | pending | | | | | |
| 26 | `unit8co__darts-3065` | pending | | | | | |
| 27 | `raullenchai__rapid-mlx-227` | pending | | | | | |
| 28 | `spack__spack-52244` | pending | | | | | |
| 29 | `hkuds__openharness-217` | pending | | | | | |
| 30 | `pypa__twine-1309` | pending | | | | | |
| 31 | `tobymao__sqlglot-7457` | pending | | | | | |
| 32 | `olofk__fusesoc-776_interface` | pending | | | | | |
| 33 | `cpp-linter__cpp-linter-hooks-206_interface` | pending | | | | | |
| 34 | `deltares__hydrolib-core-1049_interface` | pending | | | | | |
| 35 | `schemathesis__schemathesis-4087` | pending | | | | | |
| 36 | `pypsa__pypsa-1653` | pending | | | | | |
| 37 | `vprusso__toqito-1538` | pending | | | | | |
| 38 | `alibaba__opensandbox-816` | pending | | | | | |
| 39 | `raullenchai__rapid-mlx-341_interface` | pending | | | | | |
| 40 | `aallan__vera-662_interface` | pending | | | | | |
| 41 | `tox-dev__tox-3931` | pending | | | | | |
| 42 | `meltano__meltano-9929` | pending | | | | | |
| 43 | `youssofal__mtplx-21` | pending | | | | | |
| 44 | `raullenchai__rapid-mlx-289` | pending | | | | | |
| 45 | `graphistry__pygraphistry-1277` | pending | | | | | |
| 46 | `mempalace__mempalace-1004` | pending | | | | | |
| 47 | `koxudaxi__datamodel-code-generator-3070` | pending | | | | | |
| 48 | `nesquena__hermes-webui-1818` | pending | | | | | |
| 49 | `raullenchai__rapid-mlx-228` | pending | | | | | |
| 50 | `sigma67__ytmusicapi-909_interface` | pending | | | | | |

## Batches (evaluation)

Batch A (16): `databricks__dbt-databricks-1428`, `meltano__meltano-9950`, `zarr-developers__virtualizarr-979`, `copier-org__copier-2646`, `agentscope-ai__qwenpaw-3278`, `agronholm__anyio-1134`, `nesquena__hermes-webui-2056`, `nesquena__hermes-webui-330_interface`, `python-scim__scim2-models-139_interface`, `schemathesis__schemathesis-3933`, `graphistry__pygraphistry-1107_interface`, `apache__iceberg-python-3295`, `pypa__build-1027`, `beever-ai__beever-atlas-102`, `pennylaneai__pennylane-9298`, `agronholm__anyio-1121`

Batch B (0): 

