# Local media playlists
The dashboard source selector offers a repeatable, ordered queue of up to 32
uploaded videos. Add a video, move it up/down, remove it, and save the source.
The draft survives overview polling; the saved list survives restarts. Saving
the source stops the current publisher (as for ordinary file mode). Start it
explicitly afterwards. Clear the saved queue by selecting the clear action
and saving the resulting test source.

Each video must contain one H.264 stream and at most one AAC stream (or no
audio). Container family, stream order, resolution, pixel format, frame rate,
time bases, codec parameters and audio layout must match. Incompatible
queues are rejected before stopping playback; no automatic transcoding job
is created. The queue is looped by the existing FFmpeg publisher using a
local concat demuxer and video stream copy. Audio uses the existing AAC
output path. Files are restricted to immutable catalog names; remote URLs,
images, symlinks, and arbitrary concat directives are not accepted. Referenced
media cannot be deleted until its queue is cleared or the channel is deleted.

This is ordered low-overhead looping playback, not a frame-accurate switching
system or scheduled automation. Gaps depend on input timestamps; use consistent
source encoding. Scheduling, trimming and crossfade are separate milestones.
No new background service, extra video encoder or paid dependency is needed.
Production VPS CPU/RAM measurements remain outstanding.
