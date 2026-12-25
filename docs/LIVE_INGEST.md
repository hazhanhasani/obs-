# Secure OBS contribution (opt-in, unreleased)
 
StreamCore can receive a live H.264 / optional AAC contribution from desktop OBS
through its existing MediaMTX server. This is a separate **input**, not a
remote screen-capture implementation. A single FFmpeg reader/relay copies the
compressed tracks to the ordinary program path: HLS, recording and outbound
destinations continue to use that path. No new encoder, process at idle, or
paid service is required. The extra relay uses some CPU, RAM and local I/O;
production resource use has not been measured. Live contribution needs an
online sender, unlike server-side file playback.

## Enable only on a test or maintenance deployment

The normal Compose configuration has no host RTMP port. The optional overlay
publishes only host loopback port 19350 and uses the pinned MediaMTX image and
HTTP authorization. The control API remains internal. Do **not** expose port
19350 or 9997 on WAN. The dashboard and Caddy must be on the same Compose
network; never attach untrusted containers to that network.

After backup and a maintenance window, from the repository directory:
 
```sh
docker compose -f compose.yaml -f compose.ingest.yaml config --quiet
docker compose -f compose.yaml -f compose.ingest.yaml up -d --build
```

This changes/restarts the media service. Use both Compose files for maintenance
of the optional deployment. The existing stable-release updater uses the base
Compose file; optional overlay preservation across automatic updates has not
been validated. Do not rely on unattended upgrades to preserve this setting.
The default installation is unchanged.

From the OBS computer, open a tunnel using an existing authorized SSH account:
 
```sh
ssh -N -L 127.0.0.1:19350:127.0.0.1:19350 user@your-vps
```

Use a current Docker release and a host firewall that prevents access to the
contribution and control ports from other systems. Do not disable SSH host-key
verification. Keep the tunnel open during contribution.

## Dashboard and OBS

1. Select the channel, choose **ورودی زنده OBS (RTMP)** and save the source.
2. Create the private Stream Key in its input panel. It is returned only once,
   displayed for up to two minutes, and cleared when leaving the panel.
3. Start the channel; it waits without a relay until an authorized source is ready.
4. In OBS, Settings → Stream → Custom, set Server to
   `rtmp://127.0.0.1:19350/ingest` and Stream Key to the value shown by the
   dashboard. Set video to H.264 and audio to AAC (or no audio). Start Streaming.
5. The existing public program URL is unchanged: `/live/<channel>/index.m3u8`.
   The contribution path is not a public HLS path. Use only material authorized
   for public distribution; private viewer access is a separate future feature.
6. Stop in the dashboard to stop the relay and disconnect the incoming publisher.
   Stop/revoke/switch invalidate the active session; the existing supervisor
   retries connection revocation if the control API was temporarily unavailable.
   Rotating a key disconnects the old contribution; an already-started channel
   waits for a new authorized sender. Revoking the key also stops the channel.

The key is 256-bit random; only SHA-256 and the current MediaMTX connection ID
are stored in the separate private SQLite table. No private URL is included in
overview responses or FFmpeg relay arguments. Never share OBS stream keys or
screen captures of them. The internal auth endpoint is denied at Caddy and
accepts requests only from the MediaMTX service address. Internal reads and
canonical publishing are restricted to the applicable service, and external
publishing only to the scoped contribution path. Authorization fails closed.
Unsupported input tracks are disconnected; local playback remains available
with the ordinary source modes. Scheduling can arm a contribution window but
cannot start desktop OBS automatically.

## Verification and limitations

- Unit tests cover scope, key hashing, rotation/revocation, peer permissions,
  default disabled state, unauthorized/unsupported source cleanup.
- The loopback integration runs the exact pinned MediaMTX 1.23.0 release,
  dashboard and actual FFmpeg. It tests denial, H.264/AAC copy relay, public
  canonical HLS versus nonpublic contribution, rotation, stop, and existing
  local publication. Test service DNS is mapped to loopback in that isolated
  harness.
- Chromium exercises one-time key management and the mobile layout.
- Hosted CI also runs a disposable Compose deployment, with both test HTTP and
  RTMP bound to loopback, to check real DNS and Caddy routing.
- Real WAN tunnel/OBS desktop client and production load testing remain deployment acceptance
  checks; do not claim these have passed. No public plain RTMP endpoint,
  RTSP/SRT, server-side arbitrary URL pulls or seamless transitions are provided.
