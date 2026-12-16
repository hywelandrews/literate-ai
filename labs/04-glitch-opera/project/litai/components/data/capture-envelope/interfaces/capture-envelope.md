# Canvas Evidence Capture Envelope Interface

Specify the bounded canvas-only recording contract consumed by `unprompted/glitch-opera`:

- Frame rate: `30` FPS from `canvas.captureStream(30)` for `4000` milliseconds
- Filename stem: `nervous-rectangle` with `.mp4` when `mimeType` includes `mp4`, otherwise `.webm`
- Single-flight guard: concurrent capture requests are ignored while recording is active
- Cleanup: revoke object URL after triggering download, reset recording state to permit repeated captures
- Negative boundary: when `MediaRecorder` or `captureStream` is unavailable, emit an explicit `unsupported` status message and keep animation running
- Provenance honesty: video captures canvas frames only and does not claim muxed browser audio or lifecycle receipt authority.
