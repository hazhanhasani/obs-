# Private program recording
Select a running channel, choose **شروع ضبط**, and stop it explicitly when
finished. The dashboard reads the existing internal MediaMTX RTMP program and
remuxes its video and optional audio into Matroska (MKV) using FFmpeg
`-c copy`. This creates **one lightweight reader/writer per active recording**,
not another video/audio encoder or idle daemon. Stream input, encoder settings
and external destinations are unchanged. Recording starts at the next usable
video keyframe; it does not save the earlier broadcast.

- Two simultaneous recordings maximum, approximately 256 MiB or one hour per
  recording (FFmpeg packet/trailer overhead can slightly exceed the byte target).
- 2 GiB total recording quota, 128 saved/active entries maximum, at least
  512 MiB disk reserve; capacity is conservatively reserved before launching
  a writer. The existing supervisor also stops recording if free space is low
  or the source publisher stops.
- Recording is manual and off by default. It stops on source loss, time/size
  limit or server shutdown. It never reconnects or starts after a restart.
- Files and metadata stay in the existing private dashboard data volume.
  Downloads and listing require an authenticated session; start, stop and
  delete also require CSRF authorization. Arbitrary names, external URLs and
  user-supplied FFmpeg argument strings are never accepted.
- Closed files with readable video headers and a video packet are marked finished. Interrupted
  or incomplete files are identified separately and may need repair, even
  if bytes are available for download. There is no automatic deletion.
- Only delete a recording after saving anything you want to keep. Removing a
  channel does not delete its recordings. Files are not automatically restored
  into the media library; upload a converted H.264 file if needed.

Automated tests use local synthetic video and the actual remuxer (including
its start/stop, file validation, authenticated download, deletion and browser
workflow), quota and restart cases. The checksum-verified MediaMTX 1.23.0 binary was tested locally over loopback RTMP, and CI repeats the same smoke using the pinned OCI image. The new MoQ listener is explicitly disabled, since StreamCore does not use it.
Production VPS throughput and CPU usage have not been independently measured. No release or live deployment
is implied by a successful test.
