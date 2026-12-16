# Impossible Chair Geometry Interface

Provide the canonical ten-vertex, fifteen-edge 3D wireframe table consumed by
`unprompted/wireframe-projection`:

- Vertices (10): `[-1,-1,-1]`, `[1,-1,-1]`, `[1,-1,1]`, `[-1,-1,1]`, `[-0.8,0.5,-0.8]`, `[0.8,0.5,-0.8]`, `[0.7,0.3,0.8]`, `[-0.7,0.3,0.8]`, `[-0.8,1.8,-0.8]`, `[0.8,1.8,-0.8]`
- Edges (15): `[0,1]`, `[1,2]`, `[2,3]`, `[3,0]`, `[0,4]`, `[1,5]`, `[2,6]`, `[3,7]`, `[4,5]`, `[5,6]`, `[6,7]`, `[7,4]`, `[4,8]`, `[5,9]`, `[8,9]`
- Output is deterministic JSON with no DOM, WebGL, or network dependencies.
