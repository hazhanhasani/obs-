# OBS Studio parity implementation plan

**Reference:** OBS Studio 33.0.3, https://github.com/obsproject/obs-studio/tree/33.0.3. Upstream plugin families (sources, filters, transitions, encoders, outputs, WebSocket, platform capture and frontend tools) define the coverage categories. StreamCore is headless/server-hosted; the design is independent, not a desktop libobs fork.

## Compatibility matrix and sequencing
| Area | Current StreamCore | Target |
| --- | --- | --- |
| Scene collections, switching | single persisted scene per channel; local draft | named editable scene library and explicit preview-to-program action implemented locally; later continuous seamless switching |
| Sources | local H264 files, image, text, test source | playlists, solid color, authenticated network ingest, optional browser-based sources (resource budgets) |
| Audio | main video audio or silence | gain/mute, base and opt-in video routing and limiter implemented locally; live meters and additional input types remain |
| Transform/layout | normalized 8 handles, alignment, snap, lock, visibility, undo | rotation, crop, groups, multi-select, source duplication |
| Filters/transitions | limited motion effects | color/opacity/keying; validated cut/fade; no false claim of zero interruption |
| Output | RTMP/RTMPS fanout, HLS viewer | recording/replay buffer, stream presets, health, SRT if justified; no redundant transcodes |
| Studio control | responsive editor, frame preview | scene collections, hotkeys, preview/program, authenticated remote control |
| Stats/administration | process metrics and single admin | privacy-preserving metrics, bounded events, roles, protected HLS, backups |
| Desktop-only | no client OS/GPU/card access | remote capture with consent via a suitable client; platform devices/virtual camera/VST/native hardware encoders explicitly hardware-dependent |

No paid services or new persistent encoder for the scene library. No release or live VPS change before quality gates. Preserve existing data, use additive migrations, no direct OBS source copied; review upstream licenses before any reuse. Unsupported desktop hardware features must not appear as operational.

## Phase 1: named scene library (this change)
- [x] Add persistent, bounded per-channel scene snapshots, indexed media refs; no encoder restart on save/load/delete, full validation and CSRF.
- [x] Add list/create/update/load/delete API and responsive editor controls; loading is undoable, draft-only until existing explicit apply.
- [x] Test persistence, isolation, duplicate name, invalid references, deletion protection, no publisher changes, browser journey.
- [ ] Record CI and limitations; integrate only after tests pass.
 
## Subsequent phases
Implement audio mixer and safe encoder/output profiles, playlist scheduling, recording, authenticated ingest and privacy controls; then transitions, additional source/filter/transform parity and operational analytics. Benchmark each under identical controlled workloads; do not claim hardware parity without testing.
