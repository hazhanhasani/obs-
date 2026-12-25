# Private HLS viewing and request statistics (unreleased)

Every channel remains public by default. In the dashboard open **دسترسی بینندگان و آمار پخش**, enable private viewing, and create an invitation valid for one hour, one day or seven days. The private link is returned once and automatically cleared after two minutes or leaving the panel. Share it only with the intended viewer. A viewer opens the invitation, submits the prefilled key on the separate watch page, and enters the normal MediaMTX HLS player without an administrator account. The regular authenticated dashboard preview still works.

- Up to 16 concurrent invitations per channel. Each has a random 256-bit bearer token stored only as SHA-256, with a separate random invitation ID and expiry.
- Invitation tokens use a URL fragment, not a query string. The watch page removes the fragment before submission or navigation. It loads only local assets and does not store the raw key. The server issues a signed, channel-bound HttpOnly, SameSite strict cookie restricted to that channel's HLS path. Use HTTPS in normal operation (secure cookies are the default).
- Revocation or expiry blocks subsequent manifests **and** media segments. Returning to public disables the gate for that channel and erases previous invitations; making it private again does not restore them. A previously authorized viewer may have already downloaded or buffered content. This is access control, not DRM.
- The base Caddy configuration checks every HLS request before stripping the path, including public streams, so it remains enforced even without the optional OBS ingest overlay. Unknown, malformed and nested contribution paths are rejected; private segments cannot be cached by an intermediate proxy. Do not expose MediaMTX HLS port directly.
- Caddy verifies through the dashboard over the existing internal network. A temporary dashboard outage fails closed for **all** HLS viewers (including public channels); this is a security/availability tradeoff. RTMP sources and outbound destinations are unchanged. No new worker, encoder, service, or database query per HLS request.
- An atomic in-memory snapshot ensures policy and invitation checks use no SQLite on the hot path. Service DNS is cached for up to 30 seconds; fail-closed during service-address changes. Counts are bounded to 60 one-second buckets per configured channel in memory.
- The dashboard reports permitted HLS requests, permitted media-segment GET requests, and denied requests in the past 60 seconds. These are authorization decisions, not unique viewer counts, playback proof or transferred bytes. No client IP, cookie, URL token, viewing history or user identity is included in these statistics. Counts reset at restart.

## Verification

Run the unit/API and browser regression suites as usual. Caddy is pinned to official 2.11.9 Alpine by its multi-architecture digest (amd64/arm64). The disposable Compose smoke now verifies the real Caddy and MediaMTX path through the full authorization chain, including actual HLS media segments, invalid paths/forged forwards, admin preview, invitation cookie and revocation. It also checks private-policy enforcement after removing the optional ingest overlay. A local binary integration harness also supports exact official Caddy and MediaMTX builds:

```sh
python tests/viewer_proxy_smoke.py /path/to/caddy /path/to/mediamtx
python tests/benchmark_viewer.py
```

The latter is an in-process authorization microbenchmark, not a network/VPS test. A local 100,000-decision run measured approximately 1.26 µs public and 3.33 µs private per decision (Python logic and request counters only; no database read). A separate 500-request persistent loopback HTTP authorization run (real Uvicorn route, no media payload) measured median 0.316 ms and p95 0.462 ms. Full proxy/network overhead, high viewer concurrency and real production VPS resources remain to be measured. No live deployment is represented by these tests.
