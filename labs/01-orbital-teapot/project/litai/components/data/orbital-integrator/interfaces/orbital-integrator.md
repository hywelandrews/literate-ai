# Orbital Gravity Integrator Interface

Provide the deterministic three-body initial conditions and frame-based pairwise
gravity step consumed by `unprompted/orbital-teapot`:

- Body 0: position `(-80, 0)`, velocity `(0, -0.72)`, mass `8`, color `#ff8a3d`
- Body 1: position `(80, 0)`, velocity `(0, 0.72)`, mass `8`, color `#38d6c2`
- Body 2: position `(0, 115)`, velocity `(-0.62, 0)`, mass `5`, color `#73a7ff`
- Gravity slider bounds: integer `8` to `90`, initial `42`, `G = value / 100`
- Pairwise force: `distance = max(24, hypot(dx, dy))`, `f = G / (distance * distance)`
- Reset restores the exact initial body coordinates and velocities without resetting `G`.
