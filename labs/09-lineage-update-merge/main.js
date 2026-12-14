window.startLab = api => {
  let overlap = 35;
  let reparented = false;
  let assetGuard = true;
  let rebindState = '1.5.0 -> 1.5.1 (reviewed plan)';
  let frame = 0;

  const slider = api.slider(0, 100, overlap, v => {
    overlap = v;
    updateReadout();
  }, 'Local edit overlap %');
  slider.step = '5';

  api.button('Toggle ADR 0049 reparent', () => { reparented = !reparented; updateReadout(); }, true);
  api.button('Toggle asset guard', () => { assetGuard = !assetGuard; updateReadout(); }, true);
  api.button('Plan rebind-standard', () => {
    rebindState = rebindState.includes('planned') ? '1.5.1 wheel pinned (rebind-standard)' : '1.5.0 -> 1.5.1 (planned)';
    updateReadout();
  });

  function updateReadout() {
    const conflicts = Math.floor(overlap / 25);
    const autoMerged = 8 - conflicts;
    api.log(`hunks: ${autoMerged} auto-merged, ${conflicts} minimal diff3 · cache=blob:none · adr0049=${reparented ? 'continued' : 'direct'} · guard=${assetGuard ? 'hold-back' : 'off'} · ${rebindState}`);
  }

  function draw() {
    const rect = api.size();
    const {ctx} = api;
    ctx.fillStyle = '#050a10';
    ctx.fillRect(0, 0, rect.width, rect.height);

    const w = rect.width, h = rect.height;
    const conflicts = Math.floor(overlap / 25);

    ctx.fillStyle = '#0d2034';
    ctx.strokeStyle = '#73a7ff';
    ctx.lineWidth = 1.8;
    ctx.fillRect(18, 18, w - 36, 54);
    ctx.strokeRect(18, 18, w - 36, 54);
    ctx.fillStyle = '#73a7ff';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.textAlign = 'left';
    ctx.fillText('~/.cache/literate-ai/repository-lineage/ (--filter=blob:none + batched OIDs)', 30, 40);
    ctx.fillStyle = '#d1dce7';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText(
      reparented
        ? 'ADR 0049 predecessor-origin matched: legacy.git -> canonical origin (imports.json healed)'
        : 'Canonical URL key: https/ssh/.git unified -> 0 unrelated media blobs fetched',
      30, 58
    );

    const lanesTop = 94;
    const laneW = Math.min(w - 36, 560);
    const hunkW = (laneW - 7 * 6) / 8;
    for (let i = 0; i < 8; i++) {
      const isConflict = i >= 8 - conflicts;
      const x = 18 + i * (hunkW + 6);
      const pulse = Math.sin(frame * 0.05 + i) * 3;
      ctx.fillStyle = isConflict ? '#5c2e1f' : '#0e2f38';
      ctx.strokeStyle = isConflict ? '#ff8a3d' : '#38d6c2';
      ctx.lineWidth = 2;
      ctx.fillRect(x, lanesTop + pulse, hunkW, 92);
      ctx.strokeRect(x, lanesTop + pulse, hunkW, 92);
      ctx.fillStyle = '#f7f0df';
      ctx.font = 'bold 11px ui-monospace, monospace';
      ctx.textAlign = 'center';
      ctx.fillText(`H${i + 1}`, x + hunkW / 2, lanesTop + 34 + pulse);
      ctx.fillStyle = isConflict ? '#ff8a3d' : '#38d6c2';
      ctx.font = '10px ui-monospace, monospace';
      ctx.fillText(isConflict ? 'diff3' : 'auto', x + hunkW / 2, lanesTop + 56 + pulse);
    }

    const cardY = 218;
    const cardH = Math.max(96, h - cardY - 24);
    const halfW = (w - 48) / 2;

    ctx.fillStyle = '#201b3d';
    ctx.strokeStyle = assetGuard ? '#b7a3f5' : '#ff8a3d';
    ctx.lineWidth = 1.8;
    ctx.fillRect(18, cardY, halfW, cardH);
    ctx.strokeRect(18, cardY, halfW, cardH);
    ctx.textAlign = 'left';
    ctx.fillStyle = '#b7a3f5';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText('Compatibility guards', 30, cardY + 26);
    ctx.fillStyle = '#d1dce7';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText(assetGuard ? 'held: documentation-unreachable' : 'guard bypassed (risk)', 30, cardY + 50);
    ctx.fillText(assetGuard ? 'held: documentation-asset-unreferenced' : 'validate_project may fail', 30, cardY + 70);

    ctx.fillStyle = '#12253a';
    ctx.strokeStyle = '#38d6c2';
    ctx.fillRect(30 + halfW, cardY, halfW, cardH);
    ctx.strokeRect(30 + halfW, cardY, halfW, cardH);
    ctx.fillStyle = '#38d6c2';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText('Rebind & HTML tree explorer', 42 + halfW, cardY + 26);
    ctx.fillStyle = '#d1dce7';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText(rebindState, 42 + halfW, cardY + 50);
    ctx.fillText('litai render html --surface authority-graph', 42 + halfW, cardY + 70);

    frame++;
    requestAnimationFrame(draw);
  }
  updateReadout();
  draw();
};
