# Control desk reliability and resource audit (unreleased)

The existing alpha is the baseline. This change uses no new runtime dependencies,
animation engines, paid services or separate background daemon. The running VPS
and its live channels have not been touched.

## Measurable change
| Work | Before | After |
| --- | --- | --- |
| Overview polling with visible active stream | every 5 s | every 5 s |
| Visible idle dashboard | 12 requests/minute | 4 requests/minute (ideal cadence) |
| Hidden dashboard | 12 requests/minute | 0 periodic requests |
| Concurrent overview fetches | could overlap | one in flight |
| Concurrent requests for the same uncached video poster | independent ffmpeg processes | one decoder, second request uses result |
| HLS remux | eager | on-demand |

Polling pauses with the tab hidden; active browser picture-in-picture is retained.
An intentional user action still refreshes data. HLS on-demand configuration is
documented in the [MediaMTX configuration reference](https://mediamtx.org/docs/references/configuration-file).
A new viewer may experience a longer initial HLS startup. Existing publishing,
encoding and multi-destination logic is unchanged. The poster path is serialized,
atomic and bounded. Non-video media cannot replace a file-based publishing input.

These are request/process-count improvements, not measured production CPU, RAM or
latency percentages. Post-deployment validation must compare idle and live
container CPU/RAM, HLS first-viewer delay, dropped frames, encoder speed, storage
and bandwidth on the same workload.

## Verification
- Baseline Python: 75 passed, 27 subtests.
- Updated Python: 78 passed, 27 subtests.
- Node regression and existing unit suites: 63 passed.
- Browser login, six views, responsive width 390/1440, source draft retention: 2 passed.
- Actual Chromium resize-handle checks: 2 passed.
- Browser fixture uses isolated temporary data and does not contact production.
- Production load test, live RTMP/HLS soak, and all outstanding product roadmap
  features remain separate acceptance work.

The new design changes common screen surfaces, hierarchy, controls, status,
focus and responsive layouts while preserving existing scene geometry and editor
interaction semantics. The roadmap in README remains open; this is not a claim
that every OBS feature is implemented.
