# W3 B0 control: development results, not the evaluation

## `gemini-3.1-flash-lite` (`w3-b0-control-31`)

- Resolved: 4 of 8 scored; not scored: 0
- Submitted: 8
- Ended on the 60-call cap: 0; on the 60-minute cap: 0; on the token ceiling: 0
- Infrastructure endings that were re-run: 0

| Task | Ending | Cap hit | Resolved | Calls | Requests | Active min | Input tokens | Output tokens | Thought tokens | Truncated calls |
|---|---|---|---|---|---|---|---|---|---|---|
| `pab1it0__prometheus-mcp-server-76` | submitted | none | no | 19 | 19 | 1.4 | 147,890 | 1,639 | 7,326 | 0 |
| `yt-project__unyt-560` | submitted | none | yes | 23 | 25 | 11.2 | 152,274 | 1,947 | 2,587 | 0 |
| `All-Hands-AI__OpenHands-11914` | submitted | none | no | 31 | 32 | 3.4 | 493,070 | 3,205 | 7,361 | 0 |
| `astropy__astroquery-3199` | submitted | none | no | 45 | 45 | 3.1 | 1,231,316 | 4,367 | 16,545 | 0 |
| `BerriAI__litellm-16275` | submitted | none | no | 25 | 25 | 2.0 | 277,387 | 1,981 | 2,965 | 0 |
| `GenericMappingTools__pygmt-4104` | submitted | none | yes | 24 | 24 | 2.7 | 276,415 | 2,197 | 6,174 | 0 |
| `delgan__loguru-1451` | submitted | none | yes | 34 | 35 | 2.4 | 487,341 | 2,725 | 10,935 | 0 |
| `PennLINC__CuBIDS-438` | submitted | none | yes | 17 | 18 | 1.1 | 163,102 | 1,415 | 3,109 | 0 |

## `gemini-3.5-flash-lite` (`w3-b0-control-35`)

- Resolved: 5 of 8 scored; not scored: 0
- Submitted: 6
- Ended on the 60-call cap: 2; on the 60-minute cap: 0; on the token ceiling: 0
- Infrastructure endings that were re-run: 2

| Task | Ending | Cap hit | Resolved | Calls | Requests | Active min | Input tokens | Output tokens | Thought tokens | Truncated calls |
|---|---|---|---|---|---|---|---|---|---|---|
| `pab1it0__prometheus-mcp-server-76` | submitted | none | no | 41 | 43 | 4.5 | 1,173,048 | 5,193 | 20,195 | 0 |
| `yt-project__unyt-560` | submitted | none | yes | 36 | 38 | 2.9 | 826,574 | 5,531 | 5,850 | 0 |
| `All-Hands-AI__OpenHands-11914` | budget_exhausted | calls | no | 60 | 81 | 4.5 | 2,010,616 | 4,469 | 21,785 | 0 |
| `astropy__astroquery-3199` | submitted | none | yes | 60 | 66 | 6.6 | 2,355,588 | 3,518 | 15,510 | 0 |
| `BerriAI__litellm-16275` | submitted | none | no | 46 | 48 | 4.5 | 1,092,724 | 2,333 | 9,376 | 0 |
| `GenericMappingTools__pygmt-4104` | submitted | none | yes | 28 | 29 | 1.5 | 440,323 | 1,608 | 7,949 | 0 |
| `delgan__loguru-1451` | budget_exhausted | calls | yes | 60 | 62 | 5.0 | 2,359,572 | 13,680 | 17,383 | 0 |
| `PennLINC__CuBIDS-438` | submitted | none | yes | 27 | 28 | 2.1 | 571,195 | 1,349 | 6,409 | 0 |

**Decision rule:** proceed: 3.1 resolved at least 2; revision 5 proceeds
