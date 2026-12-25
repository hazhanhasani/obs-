# Scene output profiles

In the scene editor, open **کیفیت و مصرف منابع خروجی**. Select one of these profiles:

| Profile | Full scene frame rate | Video target/maxrate cap | Encoder |
| --- | ---: | ---: | --- |
| Server (default) | 25 fps | Existing server configuration | Existing server preset |
| Balanced | 20 fps | min(server, 2000 kbps) | Existing server preset |
| Economy | 15 fps | min(server, 1200 kbps) | ultrafast |

The existing 1–4 thread and 800–6000 kbps configuration validation remains in effect. These presets retain the selected canvas resolution, two-second keyframe interval, and 128 kbps AAC audio. FFmpeg evaluates the base and overlay composition at the selected FPS, not just the final encode; static media inputs also use that rate. Video decoders may still have to decode the source's native frame rate. Lower frame rate and bitrate trade motion smoothness and compression quality for lower processing/network demand. Encoder rate control is a video target/maxrate with buffer, not an absolute cap on network traffic. Actual processing cost depends on content, resolution, source decoding and host.

The selected profile is saved with each channel scene and named scene draft, supports undo/redo, and does not change the live publisher until the operator explicitly applies. Applying may restart the publisher. Older scenes keep the existing server profile. File playlists, live contribution, downstream fanout and recordings retain stream-copy behavior and are not transcoded to apply these settings.

## Verification

Run the real FFmpeg regression with `PYTHONPATH=dashboard python -m pytest tests/test_scene_output_profile.py` (project test environment). The test encodes one second at 25, 20, and 15 fps, verifies actual decoded frame counts, dimensions, graph, rate limits and preservation of settings. Run the optional local comparison with `python tests/benchmark_scene_profiles.py`. It uses generated test bars and a synthetic alpha image, no network or production data.

One local Linux cloud run (2026-12-25, FFmpeg H.264 ultrafast, two threads, 1280×720, test bars plus one semitransparent color-corrected image, five seconds per encode; three runs per profile in alternating order):

| Profile | Median child CPU seconds (user + system) | Median local FLV bytes |
| --- | ---: | ---: |
| Server | 12.244 | 1,748,606 |
| Balanced | 12.023 | 1,447,103 |
| Economy | 8.136 | 880,613 |

Economy used about 34% less process CPU time and 50% fewer muxed bytes in this specific workload. Balanced reduced file size about 17%, with little measured CPU difference. The comparison ran without realtime pacing in a shared development environment; these numbers are not production VPS capacity, realtime performance, network throughput or quality measurements.
