window.startLab = api => {
  let pyMinor = 15;
  let showTracker = true;
  let probeCycle = 0;
  let frame = 0;
  const versions = [11, 12, 13, 14, 15];
  const probes = [
    'status: ok · framework_directory=litai · locks=current',
    'tracker inspect: manifest=litai/literate.project.json · forge=github',
    'agent-entrypoints: 5/5 current -> litai/SKILL.md',
    'wheel closure: PyYAML==6.0.4 binary wheel verified for cp311-cp315'
  ];

  const slider = api.slider(11, 15, pyMinor, v => {
    pyMinor = v;
    updateReadout();
  }, 'CPython 3.x');
  slider.step = '1';
  api.button('Toggle tracker inspect', () => {
    showTracker = !showTracker;
    updateReadout();
  }, true);
  api.button('Run status probe', () => {
    probeCycle = (probeCycle + 1) % probes.length;
    updateReadout();
  });

  function updateReadout() {
    api.log(`Python 3.${pyMinor} (PyYAML==6.0.4) · ${showTracker ? 'tracker=litai/literate.project.json' : 'tracker=hidden'} · ${probes[probeCycle]}`);
  }

  function draw() {
    const rect = api.size();
    const {ctx} = api;
    ctx.fillStyle = '#050a10';
    ctx.fillRect(0, 0, rect.width, rect.height);

    const cx = rect.width * 0.42;
    const cy = rect.height * 0.48;
    const outerR = Math.min(rect.width * 0.34, rect.height * 0.36);
    const innerR = outerR * 0.62;

    // Outer repo root ring
    ctx.strokeStyle = '#73a7ff55';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(cx, cy, outerR, 0, Math.PI * 2);
    ctx.stroke();

    // Inner litai/ containment boundary
    ctx.fillStyle = '#0e2f38aa';
    ctx.strokeStyle = '#38d6c2';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(cx, cy, innerR, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = '#f7f0df';
    ctx.font = 'bold 14px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.fillText('litai/', cx, cy - 10);
    ctx.fillStyle = '#38d6c2';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText('literate.project.json', cx, cy + 8);
    ctx.fillStyle = '#9db0c4';
    ctx.fillText('components · flavors · skills', cx, cy + 24);

    // Orbiting thin root entrypoints
    const entrypoints = ['AGENTS.md', 'CLAUDE.md', 'AGENT.md', '.cursor/rules', 'openai.yaml'];
    entrypoints.forEach((label, i) => {
      const a = frame * 0.008 + (i * Math.PI * 2) / entrypoints.length;
      const x = cx + Math.cos(a) * outerR;
      const y = cy + Math.sin(a) * outerR;
      ctx.fillStyle = '#ff8a3d';
      ctx.beginPath();
      ctx.arc(x, y, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#f7f0df';
      ctx.font = '11px ui-monospace, monospace';
      ctx.fillText(label, x, y - 10);
    });

    // Right column: Python 3.11-3.15 wheel portability bars
    const bx = Math.max(rect.width * 0.72, cx + outerR + 24);
    const bw = Math.max(80, rect.width - bx - 20);
    if (bx + 60 < rect.width) {
      ctx.textAlign = 'left';
      ctx.fillStyle = '#b7a3f5';
      ctx.font = 'bold 12px ui-monospace, monospace';
      ctx.fillText('PyYAML==6.0.4 wheels', bx, 46);
      versions.forEach((minor, idx) => {
        const y = 70 + idx * 46;
        const selected = minor === pyMinor;
        ctx.fillStyle = selected ? '#143e49' : '#0d2034';
        ctx.strokeStyle = selected ? '#38d6c2' : '#ffffff2c';
        ctx.lineWidth = selected ? 2.5 : 1;
        ctx.fillRect(bx, y, bw, 34);
        ctx.strokeRect(bx, y, bw, 34);
        ctx.fillStyle = selected ? '#38d6c2' : '#d1dce7';
        ctx.font = 'bold 12px ui-monospace, monospace';
        ctx.fillText(`cp3${minor} · Python 3.${minor}`, bx + 10, y + 21);
      });
    }

    // Tracker inspect banner
    if (showTracker) {
      ctx.textAlign = 'left';
      ctx.fillStyle = '#12253a';
      ctx.strokeStyle = '#73a7ff';
      ctx.lineWidth = 1.5;
      ctx.fillRect(16, rect.height - 52, Math.min(rect.width - 32, 460), 36);
      ctx.strokeRect(16, rect.height - 52, Math.min(rect.width - 32, 460), 36);
      ctx.fillStyle = '#73a7ff';
      ctx.font = '12px ui-monospace, monospace';
      ctx.fillText('tracker inspect -> litai/literate.project.json (contained)', 26, rect.height - 30);
    }

    frame++;
    requestAnimationFrame(draw);
  }
  updateReadout();
  draw();
};
