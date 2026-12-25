# OBS Studio parity implementation plan

**Reference:** OBS Studio 33.0.3, https://github.com/obsproject/obs-studio/tree/33.0.3. Upstream plugin families (sources, filters, transitions, encoders, outputs, WebSocket, platform capture and frontend tools) define the coverage categories. StreamCore is headless/server-hosted; the design is independent, not a desktop libobs fork.

## Compatibility matrix and sequencing
| Area | Current StreamCore | Target |
| --- | --- | --- |
| Scene collections, switching | named editable scene library, explicit preview-to-program action | continuous seamless switching |
| Sources | local H264 files, image, text, test and solid-color source; bounded looping playlists, one-shot and weekly timezone-aware scheduling, optional authenticated RTMP contribution | additional authorized network sources, optional browser-based sources (resource budgets) |
| Audio | gain/mute, base and opt-in video routing and limiter, browser program peak/RMS meter | per-source meter and additional input types |
| Transform/layout | normalized 8 handles, alignment, snap, lock, visibility, undo, source crop/rotation, duplication and temporary multi-select/group movement | persistent groups, group resizing |
| Filters/transitions | motion effects, bounded media RGB corrections, H/V flip and chroma key | validated cut/fade; no false claim of zero interruption |
| Output | RTMP/RTMPS fanout, HLS viewer, private bounded stream-copy recording, RTMP contribution relay, bounded scene output profiles, private rolling replay buffer | health, SRT if justified; no redundant transcodes |
| Studio control | responsive editor, frame preview | scene collections, hotkeys, preview/program, authenticated remote control |
| Stats/administration | process metrics, single admin, revocable private HLS invitations and rolling request counts | bounded events, roles, backups, further privacy-preserving measurements |
| Desktop-only | no client OS/GPU/card access | remote capture with consent via a suitable client; platform devices/virtual camera/VST/native hardware encoders explicitly hardware-dependent |

No paid services or new persistent encoder for the scene library. No release or live VPS change before quality gates. Preserve existing data, use additive migrations, no direct OBS source copied; review upstream licenses before any reuse. Unsupported desktop hardware features must not appear as operational.

## Phase 1: named scene library (this change)
- [x] Add persistent, bounded per-channel scene snapshots, indexed media refs; no encoder restart on save/load/delete, full validation and CSRF.
- [x] Add list/create/update/load/delete API and responsive editor controls; loading is undoable, draft-only until existing explicit apply.
- [x] Test persistence, isolation, duplicate name, invalid references, deletion protection, no publisher changes, browser journey.
- [x] Record CI and limitations; integrated after successful CI.
 
## Subsequent phases
Audio mixer, playlist, one-shot and weekly scheduling and manual recording and optional authenticated RTMP contribution, private HLS and rolling request statistics implemented; continue with safe encoder/output profiles and additional privacy controls; then transitions, additional source/filter/transform parity and operational analytics. Benchmark each under identical controlled workloads; do not claim hardware parity without testing.
