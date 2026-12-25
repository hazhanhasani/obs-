# Solid-color source

Select **افزودن رنگ** in the scene editor to create a fileless rectangle.
Choose an RGB color using the source's color picker. Move or resize it
with the same geometry tools as other sources, or choose **جاگذاری در قاب**
to fill the canvas. Opacity (10–100%), z-order, visibility, lock, duplicate,
group movement, undo/redo and the existing per-layer timing/fade/slide
effects work as they do for pictures. Source-specific crop, image filters,
chroma key and audio are excluded because they are unnecessary for a
uniform color. A new source starts centered at 50% width and height so it
does not unexpectedly obscure the whole scene. Move it below other
sources to use as a background.

The server stores a validated #RRGGBB value, geometry and ordinary layer
settings in SQLite. An additive nullable source_color column preserves
old media rows. A color-source row has no associated media file; no
uploads, synthetic asset files, user-supplied paths, arbitrary FFmpeg
expressions or extra media-library references are created. The browser
draws the rectangle using a CSS fill. The actual program and real frame
preview use FFmpeg's native graph color source at the output frame rate;
no extra input reader, decoder, encoder or background process is needed.
The source is part of the existing compositor and therefore has ordinary
frame/composition cost. Hidden sources do not enter the graph at all.

Each solid uses one of the five still-source slots (colors + pictures
combined); the existing three video and eight total media/source limits
remain. The original source index and audio mappings are independent
from overlay order, so an inserted color does not shift audio tracks.
New colors and their positions are stored in named drafts, are included
in the existing undo history and persist on explicit scene application.
Draft edits and snapshots do not change the running program.
Tests verify real rendered RGB pixels, alpha, hidden sources, bounds,
mixed file sources, actual H264/AAC audio mapping, browser editing and
persistence. No VPS deployment or production benchmark is implied.

The scene library's background list refresh keeps the name draft and caret
editable while the list loads. Create/update/delete/load remain disabled until
the request completes. A delayed-response browser regression test verifies
that entering a name during a list refresh neither loses input nor starts a
mutation prematurely.
