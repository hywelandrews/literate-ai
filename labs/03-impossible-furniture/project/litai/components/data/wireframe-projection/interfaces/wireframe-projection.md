# Wireframe Perspective Projection Interface

Project the ten-vertex, fifteen-edge mesh from `unprompted.chair-geometry` into
2D canvas coordinates for `unprompted/impossible-furniture`:

- Wobble slider range: integer `0` to `100`, initial `40`, `w = value / 100`
- Per-frame horizontal wobble on vertex `i`: `x = base_x + sin(0.015 * t + i) * w * 0.3`
- Y-axis rotation angle: `a = 0.008 * t` radians
- Perspective depth `rz = x * sin(a) + z * cos(a) + 5`, scale `240 / rz`
- Screen coordinates: `(width / 2 + rx * scale, height * 0.58 - y * scale)`.
