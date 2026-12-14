window.startLab = api => {
  let mode = 'native';
  let depth = 2;
  let frame = 0;

  api.button('Native adopt', () => { mode = 'native'; updateReadout(); });
  api.button('Explicit --profile convert', () => { mode = 'convert'; updateReadout(); }, true);
  api.button('Stage onboard remove', () => { mode = 'remove'; updateReadout(); }, true);
  const slider = api.slider(1, 5, depth, v => {
    depth = v;
    updateReadout();
  }, 'Relocation depth');
  slider.step = '1';

  const meta = {
    native: {
      schema: 'native-project-bootstrap@1',
      locks: 'not-applicable',
      owner: 'Native src/ + Makefile + CI remain authority; 0 files moved',
      accent: '#38d6c2'
    },
    convert: {
      schema: 'retained-project-conversion@1',
      locks: 'locked-wrapper-graph',
      owner: 'Transactional relocation under --implementation-directory + wrapper Component',
      accent: '#ff8a3d'
    },
    remove: {
      schema: 'onboard-remove-plan@1',
      locks: 'absent',
      owner: 'Clean removal of unchanged litai/ bootstrap; native repo untouched',
      accent: '#b7a3f5'
    }
  };

  function updateReadout() {
    const m = meta[mode];
    api.log(`mode=${mode} · schema=${m.schema} · locks.state=${m.locks} · depth=${depth}`);
  }

  function draw() {
    const rect = api.size();
    const {ctx} = api;
    ctx.fillStyle = '#050a10';
    ctx.fillRect(0, 0, rect.width, rect.height);

    const w = rect.width, h = rect.height;
    const m = meta[mode];
    const colW = Math.min(220, (w - 72) / 2);
    const leftX = 24, rightX = w - colW - 24;
    const topY = 58, boxH = h - 148;

    ctx.fillStyle = '#0d2034';
    ctx.strokeStyle = mode === 'native' || mode === 'remove' ? '#38d6c2' : '#73a7ff88';
    ctx.lineWidth = mode === 'native' ? 3 : 1.5;
    ctx.fillRect(leftX, topY, colW, boxH);
    ctx.strokeRect(leftX, topY, colW, boxH);
    ctx.fillStyle = '#f7f0df';
    ctx.font = 'bold 13px ui-monospace, monospace';
    ctx.textAlign = 'left';
    ctx.fillText('Native repository', leftX + 14, topY + 28);
    ['src/', 'tests/', 'Makefile / Cargo.toml', '.github/workflows/'].forEach((item, i) => {
      const y = topY + 56 + i * 36;
      ctx.fillStyle = '#142c44';
      ctx.fillRect(leftX + 14, y, colW - 28, 26);
      ctx.fillStyle = '#d1dce7';
      ctx.font = '11px ui-monospace, monospace';
      ctx.fillText(item, leftX + 22, y + 17);
    });

    ctx.fillStyle = mode === 'remove' ? '#071523' : '#0e2f38';
    ctx.strokeStyle = m.accent;
    ctx.lineWidth = mode === 'convert' ? 3 : 2;
    if (mode === 'remove') ctx.setLineDash([6, 6]);
    ctx.fillRect(rightX, topY, colW, boxH);
    ctx.strokeRect(rightX, topY, colW, boxH);
    ctx.setLineDash([]);
    ctx.fillStyle = m.accent;
    ctx.font = 'bold 13px ui-monospace, monospace';
    ctx.fillText(mode === 'remove' ? 'litai/ (staged removal)' : 'litai/ containment', rightX + 14, topY + 28);
    const items = mode === 'native'
      ? ['literate.project.json', 'native-bootstrap@1', 'locks: not-applicable', 'SKILL.md']
      : mode === 'convert'
        ? ['literate.project.json', `relocate depth=${depth}`, 'wrapper component.md', 'component.lock.json']
        : ['verify unchanged', 'remove litai/', 'remove entrypoints', 'native tree intact'];
    items.forEach((item, i) => {
      const y = topY + 56 + i * 36;
      ctx.fillStyle = '#12253a';
      ctx.fillRect(rightX + 14, y, colW - 28, 26);
      ctx.fillStyle = '#f7f0df';
      ctx.font = '11px ui-monospace, monospace';
      ctx.fillText(item, rightX + 22, y + 17);
    });

    const midY = topY + boxH / 2;
    const pulse = (Math.sin(frame * 0.06) + 1) / 2;
    ctx.strokeStyle = m.accent;
    ctx.lineWidth = 2 + pulse * 1.5;
    ctx.beginPath();
    ctx.moveTo(leftX + colW + 4, midY);
    ctx.lineTo(rightX - 4, midY);
    ctx.stroke();

    ctx.fillStyle = '#12253a';
    ctx.strokeStyle = m.accent;
    ctx.lineWidth = 1.5;
    ctx.fillRect(24, h - 66, w - 48, 42);
    ctx.strokeRect(24, h - 66, w - 48, 42);
    ctx.fillStyle = '#f7f0df';
    ctx.font = '12px ui-monospace, monospace';
    ctx.fillText(m.owner, 36, h - 41);

    frame++;
    requestAnimationFrame(draw);
  }
  updateReadout();
  draw();
};
