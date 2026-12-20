# Glimmer smoke results · 2026-12-19

Terminal-Bench 2.1 at d49e28f1e4ddd13d289e85a5f312a66750951932. Harbor 0.24.0 ran one attempt per task serially in Docker on the same deployment. See [model settings](../MODELS.md). The proxy recorded xhigh on every request. All 194 requests completed with HTTP 200. All 12 verifier rewards were 1.

| Harness | Solved | Requests | Model seconds | Wall seconds | Prompt | Cached | Generated |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| pi | 3/3 | 38 | 212.25 | 722 | 557,831 | 523,883 | 26,507 |
| oppi | 3/3 | 67 | 418.286 | 539 | 2,173,107 | 2,117,224 | 51,397 |
| goose | 3/3 | 48 | 318.739 | 459 | 999,416 | 962,484 | 40,752 |
| awl | 3/3 | 41 | 227.166 | 330 | 671,249 | 632,796 | 27,543 |

Pi and Oppi sent a 16,384-token completion cap. Goose and awl sent no explicit cap. Goose selected max in its CLI. Oppi used Pi 1.2.0 with the checksum-verified extension at 69332e8. The extension flag appeared in all three trials and the proxy captured its system prompt.

Model seconds sum proxy request durations. Wall seconds span trial setup through grading, including idle gaps. Harbor retried Pi's fix-git setup after a network error, so the elapsed time comparison includes that delay. Cached tokens are part of prompt tokens.

This is a wiring check. The three tasks cannot separate the harnesses by accuracy or estimate repeated-run reliability. Exclude these tasks from held-out evaluation.

## smoke-glimmer-pi-s1 · 1.2.0

| Task | Reward | Requests | Model seconds |
| --- | ---: | ---: | ---: |
| cancel-async-tasks | 1 | 22 | 176.337 |
| fix-git | 1 | 9 | 21.386 |
| log-summary-date-ranges | 1 | 7 | 14.527 |

## smoke-glimmer-oppi-s1 · 1.2.0

| Task | Reward | Requests | Model seconds |
| --- | ---: | ---: | ---: |
| cancel-async-tasks | 1 | 48 | 368.737 |
| fix-git | 1 | 13 | 30.028 |
| log-summary-date-ranges | 1 | 6 | 19.521 |

## smoke-glimmer-goose-s1 · v1.63.0

| Task | Reward | Requests | Model seconds |
| --- | ---: | ---: | ---: |
| cancel-async-tasks | 1 | 27 | 274.691 |
| fix-git | 1 | 10 | 23.309 |
| log-summary-date-ranges | 1 | 11 | 20.739 |

## smoke-glimmer-awl-s1 · 0.3.0 (b0041d3)

| Task | Reward | Requests | Model seconds |
| --- | ---: | ---: | ---: |
| cancel-async-tasks | 1 | 26 | 202.821 |
| fix-git | 1 | 8 | 11.426 |
| log-summary-date-ranges | 1 | 7 | 12.919 |
