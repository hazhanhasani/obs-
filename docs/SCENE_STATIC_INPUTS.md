# Static overlay efficiency

The existing scene compositor uses FFmpeg's overlay framesync with
`eof_action=repeat` and `shortest=0`. Uploaded still images are validated as
single-frame media. Text layers are rendered as single PNGs by the existing
text renderer.

When a still layer uses **none, blink, slide-left or slide-right**, the
image demuxer now decodes one frame. Existing geometric transforms, chroma
key, color corrections and opacity run on that frame; framesync repeats
the processed frame. Scheduled visibility, blinking and slide position
continue to be computed from the running program timeline. No new worker,
disk cache, encoder or network request is needed.

Fade remains on the existing paced image-loop path because the alpha
filter itself produces different pixels every frame. Video and audio
input handling, output profiles, source ordering, draft preview and
persisted settings are unchanged. No software update can make scene
changes seamless unless that is independently verified.

## Verification and reproducible measurement

`tests/test_scene_static_inputs.py` compares the frame hashes of 2 seconds
of actual FFmpeg composition at 15, 20 and 25 fps against the original
looped inputs, with timed PNG chroma key, JPEG slide, and blinking Persian
text. It also checks mixed fade, snapshot and paced H.264/AAC output
containing video and mixed audio.

Run the isolated synthetic benchmark with normal FFmpeg, Pillow and fonts:

```sh
python scripts/benchmark-static-overlays.py
```

Local cloud computer, FFmpeg 7.1.6, 720p/25fps, 2 encoder threads,
ultrafast, 2500k profile, 3 seconds each. Background test pattern,
1920x1080 JPEG, 1280x720 transparent PNG with chroma key + slide, and
blinking Persian text. The paired runs removed input pacing to measure
cumulative FFmpeg child CPU (user + system), not wall-clock live delay.
Each output was successfully decoded as 75 H.264 video frames and
142 AAC frames. The unencoded full-size filter output separately
matched all 75 frame hashes. The lossy encoder's bitstream is not
claimed to be identical.

| Run | Legacy CPU seconds | Single-frame CPU seconds |
| --- | ---: | ---: |
| 1 | 34.114 | 9.447 |
| 2 | 34.929 | 6.588 |
| 3 | 28.021 | 6.707 |
| Median | 34.114 | 6.707 |

About **80.3% less cumulative FFmpeg CPU time on this particular
synthetic workload**. This is not a production VPS benchmark or
a universal savings estimate: results depend on image sizes, layers,
effects, CPU hardware and encoding workload. A program with video-only
sources or fades may not benefit. It does not prove lower Telegram
viewer latency or successful remote decoding.
