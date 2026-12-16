# Cathedral Capture Bottle Interface

Specify the five-second canvas-only recording contract consumed by
`unprompted/component-cathedral`:

- Frame rate: `30` FPS from `canvas.captureStream(30)` for `5000` milliseconds
- Filename stem: `tiny-disasters` with `.mp4` when `mimeType` includes `mp4`, otherwise `.webm`
- Concurrency guard: ignore overlapping capture clicks until the active recording completes and resets
- Unsupported refusal: display an explicit `unsupported` status message without halting animation when `MediaRecorder` or `captureStream` is unavailable.
