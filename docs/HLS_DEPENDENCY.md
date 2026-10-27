# HLS.js 1.7.3 light build

Used locally by the Rehab public live viewer and staff preview, with native HLS preferred when the browser supports it.

- Upstream: https://github.com/video-dev/hls.js/releases/tag/v1.7.3
- npm package: `hls.js@1.7.3`
- File: unmodified `package/dist/hls.light.min.js`
- License: Apache-2.0; original `package/LICENSE` included.
- `rehab/public/vendor/hls/provenance.json` records the npm tarball SHA-512 integrity and bundled file SHA-256.

The final viewer must use same-origin generated playlists and recheck authorization while playing.
