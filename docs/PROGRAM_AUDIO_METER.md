# Program audio meter

In the dashboard below the existing preview, select **فعال‌سازی سنجش**. The meter
shows sampled peak and RMS in dBFS (−60 to 0; values at or below −60 are displayed
as ≤ −60). It reads the program audio already decoded by the selected channel's
browser preview, before its local volume or mute controls. It does not turn on
the speaker, change the stream mix, read the microphone, record, or transmit audio.
An unsupported browser shows an explicit unavailable state.

Implementation: standard `HTMLMediaElement.captureStream()` with the captured
video track immediately stopped; only the first active audio track enters a temporary
Web Audio graph. The first two channels are analysed independently, displaying
the larger sample peak and RMS so opposite-phase stereo is not cancelled by
downmixing. No destination playback path is connected. A fixed 2048-sample
window at 10 measurements per second is used; this is a sampled peak meter,
not a continuous true-peak or LUFS loudness meter. An absent, muted, buffering,
paused or ended capture is distinguished from measured quiet audio. The meter
uses no extra HLS connection, no server process, no API requests, no additional
codec processing on the VPS and no persistent data. Client effort exists only
while enabled.

Stop measurement manually or by leaving the visible dashboard, changing channel,
resetting the player, logging out, or ending the media. Capture tracks, audio
nodes, the timer and the AudioContext are all released. It is not automatically
restarted after navigation or a hidden tab. The browser's normal player keeps
playing until its own controls or existing lifecycle stop it.

Browser support is deliberately capability-detected; no alternate audio route
or microphone capture is used on unsupported browsers (including devices that
lack standard captureStream). The meter reports the received program, not
per-layer audio levels, encoder-side peak, true peak, or latency.

Validation: real Chromium with a locally generated synthetic stereo VP9/Opus
fixture on the dashboard video confirmed antiphase signal levels, silence and
unchanged mute state, plus measurement through separate MSE audio/video buffers.
Source reset, hidden-tab cleanup, navigation and opt-out are tested. The local
headless Chromium did not support H.264/AAC MSE; production HLS codec playback
and other physical browsers are not claimed as tested. Existing CI separately
exercises live RTMP/HLS and Docker networking.

API reference: [W3C Media Capture from DOM Elements](https://www.w3.org/TR/mediacapture-fromelement/)
and [Web Audio AnalyserNode](https://developer.mozilla.org/en-US/docs/Web/API/AnalyserNode).
