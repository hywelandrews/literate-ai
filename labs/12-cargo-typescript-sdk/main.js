window.startLab = api => {
  let crates = 4;
  let pulseCount = 0;
  let sealed = true;
  let offlineVerifier = true;
  let frame = 0;

  const slider = api.slider(2, 8, crates, v => {
    crates = v;
    updateReadout();
  }, 'Sibling crates');
  slider.step = '1';

  api.button('Pulse MCP stdio frame', () => { pulseCount++; updateReadout(); });
  api.button('Verify npm seal', () => { sealed = !sealed; updateReadout(); }, true);
  api.button('Toggle offline verifier', () => { offlineVerifier = !offlineVerifier; updateReadout(); }, true);

  function updateReadout() {
    api.log(`cargo siblings=${crates} · mcp-ipc@3 frames=${pulseCount} · ts-npm-sdk=${sealed ? 'SEALED (ADR 0073)' : 'UNSEALED'} · rust-verifier=${offlineVerifier ? 'offline-locked' : 'ambient-refused'}`);
  }

  function draw() {
    const rect = api.size();
    const {ctx} = api;
    ctx.fillStyle = '#050a10';
    ctx.fillRect(0, 0, rect.width, rect.height);

    const w = rect.width, h = rect.height;
    const colW = Math.min(200, (w - 96) / 2);
    const leftX = 20, rightX = w - colW - 20;

    ctx.fillStyle = '#0d2034';
    ctx.strokeStyle = '#ff8a3d';
    ctx.lineWidth = 2;
    ctx.fillRect(leftX, 28, colW, h - 96);
    ctx.strokeRect(leftX, 28, colW, h - 96);
    ctx.textAlign = 'left';
    ctx.fillStyle = '#ff8a3d';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText('Rust/Cargo siblings', leftX + 12, 52);

    const crateH = Math.min(34, (h - 160) / crates - 6);
    for (let i = 0; i < crates; i++) {
      const y = 68 + i * (crateH + 6);
      ctx.fillStyle = '#142c44';
      ctx.strokeStyle = offlineVerifier ? '#38d6c2' : '#ff8a3d';
      ctx.lineWidth = 1.2;
      ctx.fillRect(leftX + 12, y, colW - 24, crateH);
      ctx.strokeRect(leftX + 12, y, colW - 24, crateH);
      ctx.fillStyle = '#f7f0df';
      ctx.font = '11px ui-monospace, monospace';
      ctx.fillText(`crate_${i + 1} (locked)`, leftX + 20, y + crateH * 0.65);
    }

    ctx.fillStyle = sealed ? '#0e2f38' : '#201b3d';
    ctx.strokeStyle = sealed ? '#38d6c2' : '#b7a3f5';
    ctx.lineWidth = 2.4;
    ctx.fillRect(rightX, 28, colW, h - 96);
    ctx.strokeRect(rightX, 28, colW, h - 96);
    ctx.fillStyle = sealed ? '#38d6c2' : '#b7a3f5';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText('Sealed TS npm SDK', rightX + 12, 52);
    ['index.d.ts (public ABI)', 'dist/index.mjs (ESM)', 'package.json (pinned)', sealed ? 'sha256 seal: VALID' : 'seal: RE-VERIFY'].forEach((item, i) => {
      const y = 74 + i * 44;
      ctx.fillStyle = '#12253a';
      ctx.fillRect(rightX + 12, y, colW - 24, 32);
      ctx.fillStyle = '#f7f0df';
      ctx.font = '11px ui-monospace, monospace';
      ctx.fillText(item, rightX + 20, y + 20);
    });

    const midY = h * 0.45;
    ctx.strokeStyle = '#73a7ff';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(leftX + colW + 4, midY);
    ctx.lineTo(rightX - 4, midY);
    ctx.stroke();
    const t = ((frame * 0.014) % 1);
    const px = leftX + colW + 8 + t * Math.max(12, rightX - (leftX + colW) - 16);
    ctx.fillStyle = '#38d6c2';
    ctx.beginPath();
    ctx.arc(px, midY, 5 + (pulseCount % 3), 0, Math.PI * 2);
    ctx.fill();
    ctx.textAlign = 'center';
    ctx.fillStyle = '#73a7ff';
    ctx.font = '10px ui-monospace, monospace';
    ctx.fillText('stdio MCP @3', w / 2, midY - 14);

    ctx.textAlign = 'left';
    ctx.fillStyle = '#9db0c4';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText('Flavors: cargo · javascript · macos · make · npm · rust · typescript', 20, h - 26);

    frame++;
    requestAnimationFrame(draw);
  }
  updateReadout();
  draw();
};
