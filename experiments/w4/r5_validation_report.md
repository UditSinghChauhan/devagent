# W3 T3 validation report

Generated 2026-12-24T14:52:59+00:00. No model, agent or prompt was involved. Rule: docs/DECISIONS.md, 2026-12-17, "T3 validation".

## evaluation

46 valid, 4 invalid, 0 not yet classified (infrastructure error), of 50 validated so far (of 50 in the pool).

| # | Task | Status | Reason | Gold s (ours) | Gold s (official) | Image GB | Kept |
|---|---|---|---|---|---|---|---|
| 1 | `simonw__files-to-prompt-44` | valid |  | [3.05, 1.95, 1.97] | [23.46, 21.26, 21.25] | 4.55 | no |
| 2 | `fsspec__universal_pathlib-495` | invalid | gold_unresolved: ours gold-1; gold_unresolved: ours gold-2; gold_unresolved: ours gold-3; gold_unresolved: official gold-3; graders_disagree: gold-1; graders_disagree: gold-2 | [53.92, 60.22, 60.34] | [83.66, 105.12, 89.52] | 5.28 | no |
| 3 | `pandas-dev__pandas-61105` | valid |  | [16.03, 7.14, 7.04] | [47.43, 30.44, 29.81] | 8.70 | no |
| 4 | `packit__packit-2684` | valid |  | [5.29, 3.07, 7.75] | [25.51, 25.95, 29.59] | 4.80 | no |
| 5 | `agronholm__sqlacodegen-419` | valid |  | [29.75, 24.68, 17.93] | [57.83, 50.42, 39.17] | 5.11 | no |
| 6 | `pymc-devs__pymc-7809` | valid |  | [264.69, 169.83, 185.78] | [201.97, 181.56, 190.21] | 6.38 | no |
| 7 | `getsentry__sentry-python-4179` | valid |  | [6.61, 4.43, 4.32] | [28.37, 27.16, 26.35] | 5.37 | no |
| 8 | `keras-team__keras-22330` | valid |  | [21.17, 13.34, 9.87] | [46.94, 37.74, 34.71] | 13.99 | no |
| 9 | `sunpy__sunpy-8316` | valid |  | [35.74, 34.68, 35.45] | [55.19, 54.73, 55.59] | 7.06 | no |
| 10 | `pandas-dev__pandas-64816` | valid |  | [10.84, 5.51, 5.7] | [29.02, 28.05, 28.13] | 5.63 | no |
| 11 | `Kozea__WeasyPrint-2494` | valid |  | [26.06, 3.63, 3.72] | [23.09, 23.62, 24.34] | 5.54 | no |
| 12 | `holoviz__param-1073` | valid |  | [10.4, 6.5, 6.76] | [28.77, 27.54, 29.32] | 4.66 | no |
| 13 | `tianocore__edk2-pytool-library-698` | valid |  | [4.41, 1.94, 1.91] | [21.85, 21.21, 21.2] | 4.91 | no |
| 14 | `tobymao__sqlglot-6563` | valid |  | [41.42, 31.93, 27.33] | [45.3, 56.68, 38.63] | 5.20 | no |
| 15 | `omni-us__jsonargparse-827` | valid |  | [11.71, 4.39, 4.89] | [30.82, 30.04, 28.0] | 4.71 | no |
| 16 | `skypilot-org__skypilot-8908` | valid |  | [131.42, 89.59, 73.9] | [89.52, 80.23, 78.13] | 5.78 | no |
| 17 | `pyvista__pyvista-7258` | valid |  | [16.38, 12.92, 11.06] | [45.19, 36.36, 35.0] | 15.40 | no |
| 18 | `pypa__auditwheel-568` | valid |  | [6.08, 2.55, 4.11] | [26.68, 26.35, 25.13] | 4.71 | no |
| 19 | `AzureAD__microsoft-authentication-library-for-python-795` | valid |  | [3.9, 2.18, 1.95] | [26.78, 30.24, 24.81] | 4.74 | no |
| 20 | `astropy__astropy-17705` | valid |  | [14.45, 9.26, 5.61] | [33.41, 32.98, 28.85] | 5.07 | no |
| 21 | `tox-dev__sphinx-autodoc-typehints-606` | valid |  | [8.34, 4.95, 4.88] | [28.74, 27.53, 29.46] | 4.58 | no |
| 22 | `holoviz__holoviews-6783` | valid |  | [14.28, 10.73, 10.18] | [34.62, 33.62, 33.76] | 5.35 | no |
| 23 | `yt-dlp__yt-dlp-13403` | invalid | gold_unresolved: ours gold-1; gold_unresolved: ours gold-2; gold_unresolved: ours gold-3; graders_disagree: gold-1; graders_disagree: gold-2; graders_disagree: gold-3 | [8.33, 4.99, 4.92] | [152.98, 149.23, 142.45] | 5.19 | no |
| 24 | `Aunsiels__pyformlang-35` | valid |  | [6.06, 2.72, 2.73] | [25.01, 22.19, 22.24] | 5.39 | no |
| 25 | `astropy__astropy-18818` | valid |  | [9.53, 5.53, 5.5] | [32.87, 27.36, 28.13] | 8.49 | no |
| 26 | `sympy__sympy-27708` | valid |  | [32.81, 27.81, 38.09] | [52.3, 51.05, 56.39] | 5.37 | no |
| 27 | `pytransitions__transitions-694` | valid |  | [4.77, 2.52, 2.5] | [26.36, 23.57, 24.91] | 4.75 | no |
| 28 | `lincc-frameworks__nested-pandas-425` | invalid | gold_unresolved: ours gold-1; gold_unresolved: ours gold-2; gold_unresolved: ours gold-3; graders_disagree: gold-1; graders_disagree: gold-2; graders_disagree: gold-3 | [14.22, 12.53, 12.38] | [43.25, 41.19, 40.99] | 5.69 | no |
| 29 | `scrapy__scrapy-6671` | valid |  | [6.12, 6.68, 5.24] | [33.6, 33.32, 35.51] | 5.79 | no |
| 30 | `trinodb__trino-python-client-564` | valid |  | [7.04, 3.39, 3.65] | [29.79, 24.21, 28.75] | 5.40 | no |
| 31 | `iterative__dvc-10844` | valid |  | [23.83, 23.74, 19.77] | [63.3, 42.26, 43.18] | 7.38 | no |
| 32 | `NeurodataWithoutBorders__pynwb-2056` | invalid | gold_unresolved: ours gold-1; gold_unresolved: ours gold-2; gold_unresolved: ours gold-3; graders_disagree: gold-1; graders_disagree: gold-2; graders_disagree: gold-3 | [7.45, 4.53, 10.03] | [46.02, 85.06, 67.05] | 5.58 | no |
| 33 | `ag2ai__faststream-2701` | valid |  | [7.81, 10.79, 5.63] | [39.8, 33.34, 26.24] | 4.94 | no |
| 34 | `tox-dev__tox-3683` | valid |  | [16.85, 11.95, 13.41] | [36.74, 35.47, 35.42] | 4.54 | no |
| 35 | `tobymao__sqlglot-5233` | valid |  | [4.17, 4.88, 2.54] | [33.44, 27.26, 23.94] | 5.20 | no |
| 36 | `optuna__optuna-6428` | valid |  | [42.08, 6.66, 7.37] | [64.65, 33.25, 30.91] | 19.31 | no |
| 37 | `open-telemetry__opentelemetry-python-4891` | valid |  | [4.81, 2.71, 2.2] | [26.95, 23.91, 24.36] | 4.60 | no |
| 38 | `openatx__adbutils-188` | valid |  | [41.93, 2.61, 2.63] | [23.15, 22.31, 22.45] | 5.04 | no |
| 39 | `ardupilot__methodicconfigurator-1201` | valid |  | [42.6, 39.37, 38.89] | [80.42, 78.79, 79.51] | 5.36 | no |
| 40 | `openforcefield__openff-toolkit-2026` | valid |  | [17.02, 12.26, 10.17] | [50.46, 37.97, 34.43] | 8.73 | no |
| 41 | `pallets__click-3239` | valid |  | [32.74, 2.62, 2.57] | [22.94, 22.05, 22.85] | 4.46 | no |
| 42 | `RDFLib__pySHACL-285` | valid |  | [5.85, 3.36, 3.37] | [25.18, 23.23, 23.11] | 4.81 | no |
| 43 | `sympy__sympy-28660` | valid |  | [10.84, 7.23, 7.21] | [31.86, 29.13, 28.45] | 5.64 | no |
| 44 | `python-scim__scim2-models-90` | valid |  | [4.52, 2.03, 4.16] | [25.2, 25.78, 25.44] | 4.71 | no |
| 45 | `hgrecco__pint-pandas-287` | valid |  | [17.27, 7.09, 8.41] | [33.59, 34.32, 29.76] | 4.91 | no |
| 46 | `dask__dask-11727` | valid |  | [14.84, 11.62, 10.28] | [38.86, 34.2, 34.61] | 5.37 | no |
| 47 | `sktime__sktime-8937` | valid |  | [108.9, 117.2, 82.73] | [75.92, 91.68, 79.23] | 17.33 | no |
| 48 | `conan-io__conan-19393` | valid |  | [7.21, 7.17, 7.23] | [30.31, 33.61, 32.22] | 4.78 | no |
| 49 | `pgmpy__pgmpy-2111` | valid |  | [48.12, 11.91, 40.69] | [60.97, 40.17, 32.46] | 18.37 | no |
| 50 | `vprusso__toqito-1298` | valid |  | [15.56, 6.95, 5.44] | [47.4, 28.7, 28.25] | 7.13 | no |

## Batches (evaluation)

Batch A (30): `simonw__files-to-prompt-44`, `pandas-dev__pandas-61105`, `packit__packit-2684`, `agronholm__sqlacodegen-419`, `pymc-devs__pymc-7809`, `getsentry__sentry-python-4179`, `keras-team__keras-22330`, `sunpy__sunpy-8316`, `pandas-dev__pandas-64816`, `Kozea__WeasyPrint-2494`, `holoviz__param-1073`, `tianocore__edk2-pytool-library-698`, `tobymao__sqlglot-6563`, `omni-us__jsonargparse-827`, `skypilot-org__skypilot-8908`, `pyvista__pyvista-7258`, `pypa__auditwheel-568`, `AzureAD__microsoft-authentication-library-for-python-795`, `astropy__astropy-17705`, `tox-dev__sphinx-autodoc-typehints-606`, `holoviz__holoviews-6783`, `Aunsiels__pyformlang-35`, `astropy__astropy-18818`, `sympy__sympy-27708`, `pytransitions__transitions-694`, `scrapy__scrapy-6671`, `trinodb__trino-python-client-564`, `iterative__dvc-10844`, `ag2ai__faststream-2701`, `tox-dev__tox-3683`

Batch B (16): `tobymao__sqlglot-5233`, `optuna__optuna-6428`, `open-telemetry__opentelemetry-python-4891`, `openatx__adbutils-188`, `ardupilot__methodicconfigurator-1201`, `openforcefield__openff-toolkit-2026`, `pallets__click-3239`, `RDFLib__pySHACL-285`, `sympy__sympy-28660`, `python-scim__scim2-models-90`, `hgrecco__pint-pandas-287`, `dask__dask-11727`, `sktime__sktime-8937`, `conan-io__conan-19393`, `pgmpy__pgmpy-2111`, `vprusso__toqito-1298`

