window.startLab = api => {
  let fileCount = 2400;
  let phase = 'planned';
  let frame = 0;

  const slider = api.slider(200, 5000, fileCount, v => {
    fileCount = v;
    updateReadout();
  }, 'Repository files');
  slider.step = '100';

  api.button('Plan migration', () => { phase = 'planned'; updateReadout(); }, true);
  api.button('Apply transaction', () => { phase = 'applied'; updateReadout(); });
  api.button('Inject fault & rollback', () => { phase = 'rolled-back'; updateReadout(); }, true);

  function updateReadout() {
    const skipped = Math.round(fileCount * 0.14);
    const moved = fileCount - skipped;
    api.log(`phase=${phase} · files=${fileCount} (O(1) stream) · moved=${moved} -> litai/ · skipped=${skipped} Cargo/gitignored hardlinks`);
  }

  function draw() {
    const rect = api.size();
    const {ctx} = api;
    ctx.fillStyle = '#050a10';
    ctx.fillRect(0, 0, rect.width, rect.height);

    const w = rect.width, h = rect.height;
    const leftX = 24, boxW = Math.min(160, w * 0.24), rightX = w - boxW - 24;
    const midY = h * 0.44;

    ctx.fillStyle = '#12253a';
    ctx.strokeStyle = phase === 'rolled-back' ? '#ff8a3d' : '#73a7ff';
    ctx.lineWidth = 2;
    ctx.fillRect(leftX, midY - 70, boxW, 140);
    ctx.strokeRect(leftX, midY - 70, boxW, 140);
    ctx.fillStyle = '#f7f0df';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.fillText('Legacy root', leftX + boxW / 2, midY - 36);
    ctx.fillStyle = '#9db0c4';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText(`${fileCount} entries`, leftX + boxW / 2, midY - 14);
    ctx.fillText('O(1) SHA-256', leftX + boxW / 2, midY + 8);
    ctx.fillText('ceiling: lifted', leftX + boxW / 2, midY + 28);

    ctx.fillStyle = phase === 'applied' ? '#143e49' : '#0d2034';
    ctx.strokeStyle = phase === 'applied' ? '#38d6c2' : '#ffffff33';
    ctx.lineWidth = phase === 'applied' ? 3 : 2;
    ctx.fillRect(rightX, midY - 70, boxW, 140);
    ctx.strokeRect(rightX, midY - 70, boxW, 140);
    ctx.fillStyle = '#38d6c2';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText('litai/ contained', rightX + boxW / 2, midY - 36);
    ctx.fillStyle = '#d1dce7';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText(phase === 'applied' ? 'COMMITTED' : phase === 'rolled-back' ? 'ROLLED BACK' : 'STAGED PLAN', rightX + boxW / 2, midY - 8);
    ctx.fillText('journal: atomic', rightX + boxW / 2, midY + 16);

    const spanStart = leftX + boxW + 12;
    const spanEnd = rightX - 12;
    const count = Math.min(36, Math.max(10, Math.floor(fileCount / 140)));
    for (let i = 0; i < count; i++) {
      const dir = phase === 'rolled-back' ? -1 : 1;
      const raw = ((i / count) + dir * frame * 0.006) % 1;
      const t = raw < 0 ? raw + 1 : raw;
      const isHardlink = i % 6 === 0;
      const x = spanStart + t * Math.max(20, spanEnd - spanStart);
      const y = isHardlink
        ? midY + 95 + Math.sin(t * Math.PI) * 28
        : midY - 35 + ((i % 5) * 18) + Math.sin(frame * 0.04 + i) * 4;
      ctx.fillStyle = isHardlink ? '#b7a3f5' : phase === 'rolled-back' ? '#ff8a3d' : '#38d6c2';
      ctx.beginPath();
      ctx.arc(x, y, isHardlink ? 4 : 3.2, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.fillStyle = '#201b3d';
    ctx.strokeStyle = '#b7a3f5';
    ctx.lineWidth = 1.5;
    ctx.fillRect(leftX, h - 78, w - 48, 46);
    ctx.strokeRect(leftX, h - 78, w - 48, 46);
    ctx.fillStyle = '#b7a3f5';
    ctx.font = '12px ui-monospace, monospace';
    ctx.textAlign = 'left';
    ctx.fillText('Skip lane: gitignored & Cargo target/ incremental .o hardlinks (symlinks fail closed)', leftX + 12, h - 50);

    frame++;
    requestAnimationFrame(draw);
  }
  updateReadout();
  draw();
};
