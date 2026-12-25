# Per-source chroma key

Open a media layer's **حذف رنگ پس‌زمینه (Chroma Key)** panel. Enable the
filter and pick an RGB color (green is the default). Similarity is 1–100%
of normalized RGB distance; edge softness is 0–100%. An exact match
becomes transparent. Softness blends gradually outside the threshold.
Reset disables the key and restores its own neutral settings without
altering crop, rotation, color correction, opacity, positioning or audio.

The on-canvas preview masks a bounded, static poster locally (maximum
480px on the longest side, eight cached previews); it does not request
continuous server rendering or process live video in the browser. The
existing **رندر خروجی** button renders a real frame on the server for
accurate color/alpha, including fitting, source video decoding and final
composition. Preview color can differ due to downsampling/compression.

Server processing uses a native FFmpeg RGB colorkey filter at fitted
layer resolution, followed by multiplication with original alpha.
This is important because FFmpeg colorkey alone would overwrite existing
transparency, including contain padding. Crop/rotation and fit happen
before keying; RGB correction, output-axis flip, opacity and timed
effects follow. Disabled key data leaves the previous filtergraph
unchanged. No additional encoder, decoder or idle service is introduced.
Active filters cost additional CPU and temporary frame buffers. To keep
resource demand bounded, each keyed box is limited to 2,073,600 pixels
and the sum of visible keyed boxes to 4,147,200 pixels; reduce the box
size or turn off unused key filters before saving. There is deliberately
no arbitrary filter expression or downloaded script.

The additive SQLite defaults preserve legacy scenes; the key settings
are saved with the layer, named drafts, duplicates, and undo/redo.
Locked layers cannot be edited in the editor. Program changes apply
only when the existing scene application is explicitly requested;
preview and draft edits are not live encoder changes.
Tests cover original alpha, soft edge alpha, transparent contain padding,
validation, pixel resource bounds, actual live/snapshot graph equality,
local poster preview, draft and persistence. No production VPS benchmark
or physical device test is implied.

## Local workload measurement

`python tests/benchmark_scene_chroma_key.py` compares the complete 720p,
25fps scene and two-thread x264 encoder (three alternating 3-second runs,
no realtime pacing) with one 640×360 static synthetic RGBA layer.
This test produced median child CPU times of 10.367s without key and
9.458s with key in this environment. Keying also changes the encoded
picture, so this is not isolated filter-cost measurement or evidence of
a speedup. Production/video-source CPU, RAM and real-time capacity remain
unmeasured; the pixel caps and disabled default bound the added workload.
