window.startLab = api => {
  let workers = 3;
  let aligned = true;
  let lanCache = true;
  let taskIdx = 1;
  let releaseDryRun = 'v1.5.1 dry-run: Tier 3 green · patch-id reused';
  let frame = 0;

  const slider = api.slider(1, 6, workers, v => {
    workers = v;
    updateReadout();
  }, 'Aligned workers');
  slider.step = '1';

  api.button('Align workers', () => { aligned = !aligned; updateReadout(); }, true);
  api.button('Toggle LAN cache', () => { lanCache = !lanCache; updateReadout(); }, true);
  api.button('Claim next task', () => { taskIdx = (taskIdx % 5) + 1; updateReadout(); }, true);
  api.button('Dry-run release plan', () => {
    releaseDryRun = releaseDryRun.includes('reused')
      ? 'v1.5.1 dry-run: shadow=green · 15-goal train ready'
      : 'v1.5.1 dry-run: Tier 3 green · patch-id reused';
    updateReadout();
  });

  function updateReadout() {
    api.log(`workers=${workers} (${aligned ? 'aligned+worktrees' : 're-align needed'}) · LAN-cache=${lanCache ? 'HIT' : 'COLD'} · task=#${taskIdx} (72h reclaim) · ${releaseDryRun}`);
  }

  function draw() {
    const rect = api.size();
    const {ctx} = api;
    ctx.fillStyle = '#050a10';
    ctx.fillRect(0, 0, rect.width, rect.height);

    const w = rect.width, h = rect.height;
    const osLabels = ['macOS-arm64', 'Linux-x64', 'Win11-x64', 'Linux-arm64', 'FreeBSD-arm64', 'macOS-x64'];

    const gap = 8;
    const cardW = (w - 32 - (workers - 1) * gap) / workers;
    for (let i = 0; i < workers; i++) {
      const x = 16 + i * (cardW + gap);
      ctx.fillStyle = aligned ? '#0e2f38' : '#5c2e1f';
      ctx.strokeStyle = aligned ? '#38d6c2' : '#ff8a3d';
      ctx.lineWidth = 1.8;
      ctx.fillRect(x, 20, cardW, 74);
      ctx.strokeRect(x, 20, cardW, 74);
      ctx.textAlign = 'center';
      ctx.fillStyle = '#f7f0df';
      ctx.font = 'bold 11px ui-monospace, monospace';
      ctx.fillText(osLabels[i], x + cardW / 2, 44);
      ctx.fillStyle = aligned ? '#38d6c2' : '#ff8a3d';
      ctx.font = '10px ui-monospace, monospace';
      ctx.fillText(aligned ? `wt-${i + 1} aligned` : 'drift!', x + cardW / 2, 64);
      ctx.fillStyle = '#9db0c4';
      ctx.fillText('telemetry: RO', x + cardW / 2, 82);
    }

    const midY = 122;
    ctx.fillStyle = '#0d2034';
    ctx.strokeStyle = lanCache ? '#73a7ff' : '#ff8a3d';
    ctx.lineWidth = 1.8;
    ctx.fillRect(16, midY, w - 32, 118);
    ctx.strokeRect(16, midY, w - 32, 118);
    ctx.textAlign = 'left';
    ctx.fillStyle = '#73a7ff';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText(`Action DAG + Verified LAN Cache (${lanCache ? 'WARM HIT' : 'COLD BUILD'}) · Shadow Qualification`, 28, midY + 24);

    const nodes = ['lock', 'gen', 'build', 'test', 'accept', 'pkg'];
    const span = (w - 96) / (nodes.length - 1);
    nodes.forEach((n, idx) => {
      const nx = 48 + idx * span;
      const ny = midY + 72 + Math.sin(frame * 0.05 + idx) * 6;
      if (idx < nodes.length - 1) {
        ctx.strokeStyle = lanCache ? '#38d6c288' : '#ff8a3d88';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(nx, ny);
        ctx.lineTo(48 + (idx + 1) * span, midY + 72 + Math.sin(frame * 0.05 + idx + 1) * 6);
        ctx.stroke();
      }
      ctx.fillStyle = lanCache ? '#143e49' : '#5c2e1f';
      ctx.strokeStyle = lanCache ? '#38d6c2' : '#ff8a3d';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(nx, ny, 16, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = '#f7f0df';
      ctx.font = '10px ui-monospace, monospace';
      ctx.fillText(n, nx, ny + 3);
    });

    const botY = 260;
    const botH = Math.max(92, h - botY - 20);
    const halfW = (w - 44) / 2;
    ctx.fillStyle = '#201b3d';
    ctx.strokeStyle = '#b7a3f5';
    ctx.fillRect(16, botY, halfW, botH);
    ctx.strokeRect(16, botY, halfW, botH);
    ctx.textAlign = 'left';
    ctx.fillStyle = '#b7a3f5';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText('litai task queue (ADR 0083)', 28, botY + 26);
    ctx.fillStyle = '#f7f0df';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText(`Claimed task #${taskIdx} · read-back OK`, 28, botY + 50);
    ctx.fillText('Checkpoint durable · 72h reclaim', 28, botY + 70);

    ctx.fillStyle = '#12253a';
    ctx.strokeStyle = '#38d6c2';
    ctx.fillRect(28 + halfW, botY, halfW, botH);
    ctx.strokeRect(28 + halfW, botY, halfW, botH);
    ctx.fillStyle = '#38d6c2';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText('Tiered CI & Release Train', 40 + halfW, botY + 26);
    ctx.fillStyle = '#f7f0df';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText(releaseDryRun, 40 + halfW, botY + 50);
    ctx.fillText('litai release plan --dry-run', 40 + halfW, botY + 70);

    frame++;
    requestAnimationFrame(draw);
  }
  updateReadout();
  draw();
};
