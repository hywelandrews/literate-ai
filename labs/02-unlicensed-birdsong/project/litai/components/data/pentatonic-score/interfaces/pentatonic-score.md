# Pentatonic Permit Score Interface

Provide the deterministic note sequence, scheduling cadences, and feather layout
consumed by `unprompted/unlicensed-birdsong`:

- Pentatonic scale: `[261.6, 293.7, 329.6, 392, 440]` Hz
- Step `k` note selection: index `(3 * k + floor(k / 4)) mod 5`
- Audio scheduling interval: `240` ms (single timer, user-gesture gated)
- Silent visual feather interval: `700` ms while audio is stopped
- Feather position for step `k`: `x = (47 * k) mod 700`, `y = 80 + (83 * k) mod 280`, initial life `1.0`, decay `0.985`, cull below `0.02`.
