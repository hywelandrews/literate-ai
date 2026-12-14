# Cathedral Choir Score Interface

Provide the deterministic choir pitch sequence and envelope timing consumed by
`unprompted/component-cathedral`:

- Ordered frequencies: `[110, 146.8, 164.8, 220, 293.7]` Hz
- Scheduling cadence: `360` ms per note (single timer, user-gesture gated, restartable)
- Oscillator waveform: `triangle`, gain ramp `0.0001 -> 0.05` in `30` ms, decay to `0.0001` at `350` ms, stop at `400` ms.
