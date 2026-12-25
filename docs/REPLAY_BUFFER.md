# Private replay buffer (opt-in)

While a channel is actually running, choose **فعال‌سازی بافر**. The private
buffer reads only the canonical local RTMP program, using stream copy and no
additional video or audio encoder. It retains up to six complete ~5-second
keyframe-aligned MPEG-TS segments via a rotating HLS list in /data/recordings.
There is no public HLS endpoint for this internal buffer. Size, timing, and
readiness are measured from completed segments, not a simulated timer.
Long GOPs can make the available window shorter or longer than 30 seconds;
the save window is limited to 60 seconds and 64 MiB. An unfinished segment
is not part of a clip.

**ذخیرهٔ لحظات اخیر** hard-links referenced immutable segments into a private
temporary export directory and stream-copies them to a new MKV. No encoder
is spawned; the short remux runs only when explicitly requested and has a
12-second timeout. If a segment rotates away before it is pinned, retry.
The file is checked before it becomes an authenticated recording-library
entry. Existing recordings are never overwritten or deleted. Repeated saves
are separate files, subject to the same 128-file/2 GiB library quota.

**توقف بافر** stops the reader and deletes only disposable segments. The
existing 3-second supervisor also stops it when the publisher ends, the
buffer reaches ~64 MiB, free disk approaches the 512 MiB reserve, or one
hour passes. Segment/packet overhead between checks may exceed the limit
briefly. The library remains intact. No buffer restarts automatically after
shutdown; only feature-owned scratch directories are cleaned on startup.
At most two combined live recording/replay readers are admitted, with
conservative 256 MiB per-reader disk reservation. There is no process when
the buffer is disabled. Save uses bounded local disk/CPU, not a new service.
The dashboard authorizes every action with the existing admin session and
CSRF token; exported files have the existing authenticated download/delete
controls. No remote URL input or viewer access is introduced.

Actual isolated RTMP/H264/silent AAC and mobile browser validation use
synthetic test material. No VPS deployment or production benchmark is implied.
