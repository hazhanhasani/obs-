# Changelog

## 0.10.12-alpha — broadcast control room
- Separate the primary program monitor and transport from scheduling, recording, replay and access controls.
- Dedicated two-monitor switcher: editable PVW and actual PGM, independent production docks for scene library/audio, sources and inspector.
- Opt-in monitoring reuses the only HLS player for the exact selected scene channel; leaving the studio or hiding the tab releases playback. No extra server-side encoder or stream mutation.

## 0.10.11-alpha — persistent scene program switching
- Keep one active scene renderer and persistent stream-copy RTMP publishing process; stage one compatible candidate, validate its AVC/AAC configuration and IDR, then rebase timestamps and switch without replacing egress.
- No-op save leaves program untouched; preserve old scene on pre-cut rejection or timeout, transactional persistence, explicit rejection of incompatible live canvas/profile/source changes, bounded CPU/buffer and true process cleanup.
- Actual integrated API + MediaMTX + local destination receiver tests keep all three connections/PIDs while decoded picture changes. This is not a guarantee against network or server failures.

## 0.10.10-alpha — private Telegram media library imports
- Optional owner-only Telegram Bot API worker, disabled by default, imports bounded media using the same local validators and persists idempotent receipts.
- Approved document types remain opaque attachment-only downloads; no embedding, execution, extraction or playback. 20 MB per bot download, 200 retained bot files and 512 MiB aggregate.

## 0.10.9-alpha — independent audio source
- Upload validated audio-only MP3/WAV/M4A/AAC/OGG/OPUS/FLAC files to the media library; add one looping music source with mute and gain to the scene mixer.
- Preserve music in live scene settings, named drafts and undo/redo; prevent deleting referenced audio and keep it out of visual/video-only selectors. One existing AAC stream and video encoder; no extra broadcast process.

## 0.10.8-alpha — verify RTMPS peer certificates
- Explicitly enable TLS verification with the Debian CA bundle for RTMPS relays; FFmpeg 7.x otherwise defaults to verification disabled. Plain RTMP is unchanged.
- Actual isolated TLS handshake tests on the Debian GnuTLS FFmpeg build reject untrusted certificates and wrong hostnames before RTMP bytes, and accept a trusted matching certificate. No insecure fallback.

## 0.10.7-alpha — local output bitrate diagnostics
- Measure recent local FFmpeg muxed output rate from validated byte counters and monotonic elapsed time, without extra network traffic or decoding.
- Clearly label that remote viewer playback is unverified; show unavailable for missing, reset or stale counters.

## 0.10.6-alpha — lightweight deferred update checks
- Discover new releases on the existing timer, then check active streams and imminent scheduling before fetching Git history.
- Keep ancestry, pre-backup and pre-rollout safety checks intact; check-only behavior is unchanged.
- Regression tests exercise active, scheduled, unavailable, invalid, idle and explicit live-update settings.

## 0.10.5-alpha — static scene input efficiency
- Decode static image and text overlays once, repeating already-filtered pixels on the program timeline; movement, blinking and scheduled visibility remain live.
- Preserve the existing looping path for per-frame alpha fades and all video/audio sources. No extra encoder, cache service or changes to scene geometry.
- Regression tests compare exact unencoded video frame hashes against the previous looping pipeline and validate paced H.264/AAC output with mixed audio.

## 0.10.4-alpha — local frontend assets and TLS hardening
- Serve pinned unmodified Hls.js and Bootstrap Icons/font assets locally, with upstream license notices, SHA-256 inventory and offline browser regression.
- Remove third-party CDN trust from CSP; allow HLS's local blob worker. Cache only public vendor assets for one day, leaving authenticated data and HTML no-store.
- Add HTTPS-only HSTS with a conservative one-day policy (no preload or subdomains), and a Compose config generation so existing Caddy deployments reload the changed config. Real loopback HTTP/TLS regression verifies behavior.
- These improvements remove a browser network dependency; they do not certify remote Telegram viewer playback or add an encoder.

## 0.10.3-alpha — scene workbench and preview latency
- Reorganize studio into compact command deck, main canvas, source manager, inspector and configuration dock; three panes on wide screens, mobile jump links and draft indicator outside program pixels.
- Lower Hls.js preview target from three to two segments with bounded four-segment latency threshold and 1.05x catch-up. Show library-estimated live-edge distance; not remote delivery latency.
- Bounded local output media pace deficit using existing FFmpeg progress, shown per RTMP destination. No extra encoder, decoder, network stream or unsupported remote latency claim.

## 0.10.2-alpha — bounded local event history and login polish
- Rounded focus treatment on the entire login field, readable primary and busy button states, mobile keyboard focus and autofill styling.
- Authenticated operator/automated schedule event history in System, fixed codes only, no request data, credentials, IDs or addresses.
- 512 rows / 14-day retention, sampled failed login; manual paginated reads, no new polling or daemon.
- Best-effort logging with 250 ms SQLite lock guard, no broadcast interruption or compliance audit claim.

## 0.10.1-alpha — validated VPS-downloadable releases
- Automated release publication for versioned alpha commits on main after full CI; exact tag, pinned installer, REVISION and SHA256SUMS assets. Stable tags remain separate.
- Explicit opt-in alpha channel, numeric release selection, matching prerelease metadata and main ancestry; stable default preserved.
- Recheck active/imminent broadcasts before rollout, preserve optional ingress overlay, no production deployment or zero-downtime claim.

## 0.10.0-alpha — VPS evaluation snapshot
- Persian public README and deployment guide; eight-step terminal installer with true progress, elapsed times, no-op preview and exact commit pinning.
- Existing-install upgrade checks, private SQLite/config backup, active/imminent broadcast guard and overlay protection.
- Includes accumulated scene, audio, scheduling, playback, privacy, recording and replay improvements below. No production VPS deployment or stable release is claimed.

## Unreleased — browser program audio meter
- Opt-in sampled peak and RMS from the existing program player; separate stereo analysis, no microphone, output audio, network stream or server process.
- Release capture and Web Audio on stop, hidden tab, navigation and source reset; explicit unsupported/no audio states.
- Real Chromium decoded media and separate MSE audio/video verification.

## Unreleased — weekly broadcast schedule
- One or more weekdays, explicit IANA timezone and bounded elapsed duration.
- DST gap/fold handling, missed-window skipping and existing manual override.
- Additive SQLite migration, existing supervisor, no extra daemon or encoder.

## Unreleased — solid-color source
- Fileless, editable RGB layers with geometry, opacity, timing, ordering, lock, groups and named scene persistence.
- Native FFmpeg graph color source; independent input numbering preserves existing audio maps.
- Shares the existing still-image quota; actual rendered pixels and mixed H264/AAC tests.

## Unreleased — chroma key
- Per-media-layer RGB key with adjustable color, similarity and edge softness; preserves original alpha and transparent sizing padding.
- Bounded static browser preview and real FFmpeg snapshot, additive persistence, named drafts and undo.
- Caps keyed pixel area and skips the complete key graph when disabled.

## Unreleased — private replay buffer
- Opt-in rolling completed segments, explicit clip saving to the private recording library, stream copy throughout.
- Shared reader limits, bounded disk/time, authenticated controls and disposable scratch cleanup.

## Unreleased — temporary multi-selection
- Touch-friendly per-layer selection and bounded group dragging, direction controls and keyboard movement.
- Atomic undo/redo; locked or hidden layers excluded; no encoder or storage changes.

## Unreleased — source crop and rotation
- Bounded four-edge source crops and clockwise quarter-turn rotation with independent reset, undo and persistence.
- Maintain unrotated selection handles and source fit; shared actual FFmpeg composition graph.
- Real asymmetric RGBA pixel and browser geometry verification.

## Unreleased — scene output profiles
- Per-scene server, balanced and economy presets with compatible composition frame rate, bitrate caps, and two-second keyframes.
- Additive persistence, undo and named scenes; no additional encoder.
- Real FFmpeg/ffprobe frame count verification and optional CPU comparison.

## Unreleased — media source filters
- Per-layer brightness, contrast, saturation and horizontal/vertical flip with reset, undo and named scene persistence.
- Bounded RGB corrections at scaled layer size, preserve alpha and skip neutral filters; still one encoder.
- Actual RGBA pixel and shared live/snapshot graph verification.

## Unreleased — private HLS viewing
- Per-channel opt-in private viewing, expiring and revocable invitation tokens, scoped signed viewer cookies.
- Authorization of every HLS manifest and segment in the base Caddy route; default public mode, fail-closed.
- Bounded in-memory 60-second authorization request statistics without viewer tracking.
- Separate responsive Persian invitation page, API and real Caddy/MediaMTX tests.

## Unreleased — secure OBS live contribution
- Opt-in loopback RTMP ingress, channel-scoped hashed private keys and actual connection revocation.
- Single compressed packet relay without video or audio re-encoding; existing HLS, destinations and recording path unchanged.
- Private contribution path, internal-only auth/control, default deployment unchanged.
- Actual pinned MediaMTX loopback smoke, unit and mobile-browser tests.

## Unreleased — private program recordings
- Explicit start/stop and authenticated MKV download/delete with no re-encoding.
- Per-recording and total limits, disk reserve, interrupted-state recovery.
- Real local FFmpeg recording, MediaMTX loopback RTMP and browser workflow tests.
- Pin MediaMTX 1.23.0 OCI digest and disable the unused MoQ listener.


## Unreleased — broadcast scheduling
- Persistent one-shot start/stop windows using the existing supervisor; no extra worker.
- Local-time input, UTC storage, missed-window handling, manual override and cancellation.
- Deterministic supervisor tests and mobile browser scheduling workflow.


## Unreleased — media playlist
- Ordered, editable and persistent local video queues (32 items maximum).
- Compatible files loop with a single publisher and H.264 stream copy.
- Strict media compatibility validation, queue reference protection and explicit source apply.
- Real FFmpeg order/loop tests and mobile browser queue workflow.


All significant StreamCore changes are documented here.

This project is still in alpha; stable release guarantees and migration automation are not yet available.

## [Unreleased]

- Add bounded scene audio mixing, mute and per-video gain, retaining a single publishing encoder.
- Add measured FFmpeg gain/mute tests and browser persistence coverage.

- Add a bounded, named scene library per channel, with draft-only load, update, and removal.
- Duplicate text and media layers with independent IDs, history and existing resource limits.

- Redesign shared control-desk and scene-editor surfaces for consistent responsive RTL operation.
- Display verified panel connection status rather than a hard-coded online label.
- Coalesce dashboard refreshes, back off idle polling, and stop hidden-tab preview work.
- Preserve unsaved source selection across refreshes and reject images as file-publishing input.
- Serialize video poster decoding and cache completed output atomically.
- Make the HLS remux on demand; add regression tests and a measured request-count audit.

## [0.9.1-alpha] — 2026-10-19

### Fixed
- Make the dismissed mobile sidebar immediately ignore pointer input during
  its closing transition. CI exposed the drawer intercepting the 430px portrait
  east-handle gesture before its animation finished.
- Add a deterministic slow-transition browser regression that identifies the
  blocking DOM element, and include actual hit targets in failure diagnostics.
- Invalidate base styles and scene assets with 0.9.1 versions.

## [0.9.0-alpha] — 2026-10-19

### Added
- OBS-inspired geometry-first picking and eight resize handles, with fixed
  opposite edges, adaptive non-overlapping edge controls and 44px corner targets.
- Explicit aspect preservation, optional CSS-pixel snapping with guides and
  Ctrl/Command bypass, 100-step undo/redo and Escape gesture rollback.
- Keyboard source selection, pixel-based nudging, delete and undo/redo shortcuts;
  text fields retain native keyboard editing.
- Editor-only zoom and mouse/pen/native-touch hand navigation, intrinsic-aspect
  Fit, Stretch, center and default-box reset.
- Persisted source locking, visibility and shared media/text stacking. Additive
  SQLite migrations preserve existing coordinates and legacy composition order.
- One FFmpeg source composition loop shared by previews and published output;
  hidden sources remain saved but are not decoded or composited.

### Fixed
- Keep keyboard focus in the canvas after history restoration.
- Verify every supplied source property in save responses, not only geometry.
- Reject duplicate identifiers across media and text before persistence.
- Invalidate scene assets with 0.9.0 versions and update the displayed version.

### Validation and rollout
- Add pure transform/history, SQLite migration, and real browser input tests,
  including decoded FFmpeg pixels for mixed source order and hidden layers.
- Full backend deployment is required during an idle maintenance window;
  frontend-only copying is insufficient. No live installation is restarted.
- This remains an alpha web editor; no physical Android verification or native
  OBS feature parity is claimed. See `docs/OBS_EDITOR_PARITY.md`.

## [0.8.1-alpha] — 2026-10-19

### Fixed
- Use native buttons for resize grips. Chromium's mobile touch adjustment
  retargeted a finite finger contact on decorative span grips to the nearby
  media role=button, starting a move instead of a resize.
- Invalidate editor assets with 0.8.1 versions.

### Validation
- Add input tests at the visible orange grip, with touch contact radii of
  1, 8, 14 and 22 CSS pixels and device scale factors 1, 2.75 and 3.
- Verify actual pointer targets, all four opposite-edge anchors, dimensions,
  SQLite persistence and reload. Point-only center-of-hitbox tests did not
  cover this Chromium touch-adjustment behavior.
- Physical Android verification still requires testing the updated installation.

## [0.8.0-alpha] — 2026-10-19

### Fixed
- Permit dynamic style attributes under production CSP; previously pointermove
  CSSOM updates worked but HTML reconstruction rejected saved geometry.
- Permit Blob images for the actual FFmpeg preview.
- Separate transform controls from media stacking, opacity and animation.
- Replace overlapping tiny-logo grips with independent outward 44px targets.
- Expose off-frame editing controls and use the displayed content rectangle.
- Preserve stable DOM, last-frame geometry, cancellation and save response state.
- Use Pointer Events exclusively where supported, with legacy-only fallbacks.

### Added
- A pure, testable transform engine with opposite-corner anchoring and rAF paint.
- 1920×1080 landscape output, with existing geometry preserved on preset changes.
- 0.1% minimum media/text size, synchronized across API and renderer.
- Real browser mouse/touch/pen tests against production CSP, API and SQLite;
  decoded FFmpeg pixel comparisons in all four output presets.
- Browser interaction gates in both validation and release workflows.

### Compatibility and rollout
- Existing databases and stored scene geometry are preserved.
- Asset query versions are 0.8.0 to invalidate cached editor code/styles.
- Physical Android/WebView and live production rollout remain unverified.
- Main does not trigger unattended installation: the updater requires a stable
  published Release and defaults to postponing updates during active streams.

## [0.7.3-alpha] — 2026-10-19

### Fixed
- Resolve legacy CSS specificity override which stacked all four mobile
  resize handles at the SE (bottom-right) corner.
- Position actual northwest, northeast, southwest and southeast hit targets
  independently at mobile and desktop viewports.
- Preserve the opposite edge on extreme corner resizes and prevent quick-size
  controls from changing intentionally off-canvas X/Y coordinates.
- Bust stale Android browser CSS/JS with `v0.7.3` asset query versions.

### Validation
- Add real headless Chrome DOM hit-target regression to GitHub Actions.
- Existing FFmpeg and JavaScript tests remain part of the CI gate.
- Physical Android and live Telegram production verification remain pending.

## [0.7.2-alpha] — 2026-10-19

### Fixed
- Removed 0..100% viewport confinement from scene layer position and bounds.
- Matched media and text layer validation to FFmpeg's offscreen overlay
  semantics; negative and larger-than-canvas positions no longer fail Save.
- Added independent NW, NE, SW and SE mobile resize handles with opposite-edge
  anchoring; unchanged selected layer DOM while pointer capture is active.
- Added dedicated recovery control for layers that leave the visible canvas.
- Added 0.1% precision numeric X/Y/Width/Height editing.

### Validation
- Scene touch gestures, four-corner anchors, offscreen transforms and
  real FFmpeg/JPEG clipping tests are covered by automated regression tests.
- CI and VPS streaming verification must pass before live deployment.

## [0.7.1-alpha] — 2026-10-19

### Fixed
- Remove mandatory 1280×720 composition for portrait video/photo sources.
- Persist a channel-specific output preset with a backward-compatible SQLite
  table; existing channels remain landscape by default.
- Use the same 9:16 dimensions for FFmpeg filters, text PNGs, test background
  and authenticated draft snapshot.
- Adapt the Scene Studio canvas and Dashboard HLS preview for portrait video.
- Refresh versioned JavaScript/CSS URLs to avoid stale Android browser assets.

### Added
- 720×1280 portrait and 1080×1920 portrait-Full-HD output options.
- Nine Python orientation tests and three new UI selection tests.

### Operational notes
- All 22 simulated JavaScript regressions passed; Python CI outcome and
  live Telegram comparison remain pending.
- Higher-resolution portrait streams require more CPU and bandwidth.
- No GitHub stable release or VPS automatic deployment was triggered.

## [0.7.0-alpha] — 2026-10-19

### Added
- Canonical 1280×720 bounding-box math for scene overlays.
- OBS-inspired stretch mode in addition to Contain and Cover.
- Optional Safe Area guides for mobile composition.
- Stable SemVer GitHub Release detector and systemd six-hour checks.
- Backups for `.env` and SQLite before any unattended Docker rebuild.
- Health-gated deployment and best-effort container/code rollback.
- Release publishing CI gate requiring shell, Python, Node and Docker tests.

### Fixed
- Installer preserves existing custom environment variables and encryption keys.
- Live streams postpone automatic redeployments unless explicitly allowed.

### Validation status
- 19 source-level mobile editor regressions succeeded in isolated harness.
- New geometry and update selection unit tests added; GitHub Actions outcome
  and production VPS rollout have not yet been confirmed.
- No stable Release has been tagged/published by this change.

## [0.6.2-alpha] — 2026-10-19

### Fixed
- Replace muted CSS color bars in Scene Studio with an authenticated JPEG
  frame generated from the actual FFmpeg `testsrc2` 1280×720 input.
- Visibly distinguish unsaved scene drafts from the live stream using an
  overlay that does not intercept touch gestures.
- Retain a CSS-only fallback when FFmpeg snapshot generation is unavailable.
- Bump editor JS/CSS cache keys to 0.6.2.

### Validation
- 18 source-based mobile interaction, draft/live state, and destination tests passed.
- Added integration coverage for authenticated 1280×720 FFmpeg test-pattern rendering.
- Source is committed; VPS rollout and live Telegram output equivalence are not yet verified.

## [0.6.1-alpha] — 2026-10-19

### Fixed
- Wire the server-side FFmpeg scene snapshot into the studio layout comparison flow.
- Warn when Telegram destinations broadcast a different channel than the one currently edited.
- Add a deliberate one-click switch to the channel configured for Telegram, without automatically remapping destinations.
- Highlight when a selected channel is not in scene mode or its local encoder is stalled.
- Match letterbox color in Studio to the actual black-background broadcast canvas.
- Bump scene editor JS/CSS asset URLs to avoid stale mobile layouts.

### Tests
- Sixteen source-level mobile editor/persistence/destination tests passed.
- Added authenticated FFmpeg preview API tests for CSRF, invalid drafts, concurrency and non-disruptive rendering.
- End-to-end VPS deployment and Telegram comparison are still pending.

## [0.6.0-alpha] — 2026-10-19

### Added
- Local FFmpeg progress tracking via a bounded in-memory collector.
- Five-second sampling of per-channel encoder FPS, speed, CPU and RSS memory.
- Encoder health states: stopped, starting, healthy, slow, no-data and stalled.
- RTL status widgets on the main dashboard and system management screen.

### Output parity
- Added authenticated FFmpeg JPEG rendering for unsaved scene drafts using the same compositor filters as live streaming.
- The draft snapshot is isolated from SQLite writes and existing publishers and never uploads to Telegram.
- One snapshot at a time, a 25-second timeout and non-cacheable JPEG responses protect the VPS.
- Added an exact 1280×720 pixel-position FFmpeg test and API persistence/authentication regression tests.
- The editor now distinguishes approximate CSS layout from true FFmpeg output before saving.

### Security and reliability
- Monitoring endpoint uses the existing authenticated `/api/overview`.
- Progress output is whitelisted and retains no RTMP secrets.
- PID isolation prevents a stopped encoder's progress from contaminating a restarted channel.
- Added Python collector/API tests and Node.js dashboard rendering tests.

### Deployment
- Source changes only; no VPS or live streams have been modified.
- Live FFmpeg / MediaMTX validation and longer-duration reliability tests are pending.
- See [Encoder Monitoring](docs/MONITORING.md).

## [0.5.3-alpha] — 2026-10-19

### Fixed
- Remove the orange highlight that misleadingly outlined the entire scene while the user resized a layer.
- Replace the 40px solid orange resize square that obscured small overlays with a 14px visible grip and a large transparent mobile touch target.
- Let the drag handle protrude from an image corner without clipping the image.
- Force refresh of both versioned CSS and JavaScript scene assets.

### Validation
- 12 simulated gesture and CSS/DOM regression cases passed, including the new case derived from the user's Android screen recording.
- End-to-end installation and physical Android QA remain outstanding.

## [0.5.2-alpha] — 2026-10-19

### Fixed
- Prevent periodic dashboard polling from re-rendering a layer during active mobile drag/resize.
- Continue tracking the finger after pointer capture is unexpectedly lost in Android WebViews.
- Avoid reverting geometry when a drag ends outside the editor canvas.
- Verify that the scene API returns the exact saved positions and dimensions before reporting success.
- Prevent stale scene editor assets after updates with versioned JS/CSS URLs.

### Improved
- Show live X/Y/width/height percent feedback when selecting and resizing a layer.
- Add quick 25%, 50%, 75% size presets for small touch targets.
- Preserve requested preset size when a layer is too close to the canvas edge by moving it into bounds.
- Expand mobile gesture regression coverage to 11 test scenarios, including 390px viewport and refresh races.

### Deployment
- Repository-only change; the connected VPS has **not** been updated.
- See [Mobile Scene Debugging](docs/MOBILE_SCENE_DEBUG.md) for rollout and verification.

## [0.5.1-alpha] — 2026-10-19

### Improved
- Add bounded low-CPU encoding profiles for shared VPS deployments.
- Validate source files, text rendering, and filter configuration before replacing an active scene.
- Add FFmpeg compositing smoke-test coverage and performance documentation.

## [0.5.0-alpha] — 2026-10-19

### Added
- Persian/English text overlays with background, font, position, opacity and outline.
- Lightweight Fade, Slide Left, Slide Right, Blink animations.
- Start, duration and repeat timing controls for text and media layers.

## [0.4.1-alpha] — 2026-10-19

### Fixed
- Preserve drag/resize geometry when lifting a finger on the editor canvas.
- Enlarge mobile resize handle and add the first pointer-event regression tests.

## [0.4.0-alpha] — 2026-10-19

### Added
- Compose one background video with multiple simultaneous video/image layers.
- Mobile drag/resize, layer stacking, Contain/Cover options and scene persistence.

## [0.3.1-alpha] — 2026-10-19

### Improved
- Upload progress and cancel controls on mobile.
- Raw media streaming upload endpoint and file validation.
- Prevent video preview from floating over other tabs.

## [0.3.0-alpha] — 2026-10-19

### Added
- RTMP/RTMPS multistream outputs with independent publisher processes.
- Encrypted destination keys and per-output enable/disable controls.

## [0.2.0-alpha] — 2026-10-19

### Added
- Persian RTL control center for VPS-based broadcasting.
- Authenticated dashboard, HLS monitor, FFmpeg + MediaMTX backend and one-command installer.
