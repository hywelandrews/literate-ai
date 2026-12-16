# Nervous Rectangle Rehearsal Stage Interface

Provide the frame choreography and drone parameters for `unprompted/glitch-opera`:

- Background fill per frame `t`: `hsl((0.7 * t) mod 360 45% 7%)`
- Eighteen translucent rectangles (`i = 0..17`), alternating `#ff8a3d99` (even) and `#38d6c299` (odd)
- Center `(width/2 + sin(0.013*t + i)*width*0.38, height/2 + cos(0.017*t + 2*i)*height*0.32)`
- Half-height `s = 18 + sin(0.03*t + i)*14`, width `6*s`, height `2*s`, rotation `0.004*t + i`
- Ominous drone: single `55` Hz `sawtooth` oscillator at gain `0.025`, user-gesture gated, idempotent on repeated activation.
