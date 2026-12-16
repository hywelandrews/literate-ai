# Cathedral Particle Swarm Interface

Provide the ninety-particle orbital/Lissajous dynamics consumed by
`unprompted/component-cathedral`:

- Count: `90` particles (`i = 0..89`), initial angle `0.7 * i`, base radius `30 + (29 * i mod 210)`, base speed `0.002 + (i mod 9) * 0.0004`
- Per-frame advance at frame `t`: `angle += speed * (1 + 0.3 * sin(0.01 * t + i))`
- Modulated radius: `rr = r * (0.7 + 0.3 * sin(0.008 * t + i))`
- Position relative to canvas center: `(cos(angle) * rr, sin(1.7 * angle) * rr * 0.72)`
- Dot radius `2 + (i mod 5)`, alternating `#ff8a3d80`, `#38d6c280`, `#73a7ff70` with `lighter` additive blending.
