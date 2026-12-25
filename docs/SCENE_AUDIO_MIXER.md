# Scene audio mixer (unreleased)

The scene studio can mix audio from the base video and up to three video sources
using the existing single FFmpeg publishing process. Older scenes keep their
previous behavior: base audio on, additional sources muted. Existing video
encoder and destination relay settings remain unchanged.

- Open Audio mixer: toggle base audio and set gain (-60 to +12 dB).
- Select a visible video overlay: enable its audio independently and set gain.
- Audio from images, text and timed video overlays is not supported. Changing
  an enabled video to a scheduled/timed overlay mutes it explicitly.
- When no selected source has an audio track, the existing silence source is used.
- For one unmodified source, map it directly. For one adjusted source, use
  volume and a limiter only when boosting. For multiple sources, normalize and
  mix at 48 kHz stereo with a limiter.
- Preview snapshots are video only and do not probe or mix audio. Save/apply
  changes the live scene through the existing publisher restart path; recording,
  live meters and seamless audio adjustments are not part of this phase.
- Named scene snapshots preserve audio settings. The migration is additive.

Verification: unit tests cover defaults, negative gain, mute, overlay limits,
invalid arguments and a real isolated FFmpeg mixed output. Actual rendered
samples are measured with volumedetect: negative 10 dB adjustment is within
2 dB of target and mute below -70 dB. The browser test exercises the UI,
publishing API and persisted settings. No live RTMP service is contacted and
no production CPU/RAM benchmark is claimed.
