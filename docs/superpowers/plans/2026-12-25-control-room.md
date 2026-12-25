# Broadcast control room redesign

Goal: an operator can start/stop the selected program, edit a scene and find advanced tools without scrolling through unrelated forms. Preserve the current API, authentication, media pipeline, and draft state; no new services, render loops, or external requests.

- [ ] Add real browser checks at 1280×720, 1440×900 and 390×844: the main monitor and transport controls sit together; recording/scheduling and access management are distinct below the primary controls; studio canvas is large enough and save stays near the command bar; advanced panels do not inflate the canvas dock; verify no document overflow.
- [ ] Reorganize dashboard markup in `dashboard/static/index.html` and theme `styles.css` into monitor, transport, production tools and metrics. Keep every existing control ID and API behavior.
- [ ] Reorganize studio into command bar, preview, layer stack, inspector, and separate workspace settings. Add a real monitor-program action using existing dashboard player for the exact selected scene channel, preserving unsaved drafts and avoiding any live changes.
- [ ] Verify real browser screenshots and existing scene/gesture/audio/recording flows. Release only after CI, cumulative with prior version. Keep existing HLS polling/decoder lifecycle and VPS update deferral.

## Revised approved direction from feedback
Do not ship the cosmetic-only draft. Two distinct Preview/Program monitors, a real TAKE action applying the draft, program monitoring explicitly opt-in using the one existing HLS decoder, categorized navigation and independent source/audio/inspector docks. Preserve the previous release cleanup fix in cumulative history; no interruption of active VPS streaming.
