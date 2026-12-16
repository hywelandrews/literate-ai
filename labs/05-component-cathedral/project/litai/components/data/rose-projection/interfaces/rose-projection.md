# Cathedral Rose Spoke Projection Interface

Provide the ten rotating 3D projected spokes consumed by
`unprompted/component-cathedral`:

- Spoke count: `10` (`i = 0..9`), drawn in `source-over` mode after particle blending resets
- Angle at frame `t`: `a = 0.006 * t + i * pi / 5`
- 3D offset: `x = cos(a) * 95`, depth `z = sin(a) * 95 + 260`, scale `s = 420 / z`
- Line from `(cx, cy)` to `(cx + x * s, cy + sin(2 * a) * 120 * s)`, width `3`, alternating `#ff8a3d` (even) and `#38d6c2` (odd).
