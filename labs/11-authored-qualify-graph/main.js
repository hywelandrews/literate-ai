window.startLab = api => {
  let budget = 3;
  let attempt = 1;
  let promoted = false;
  let frame = 0;

  const slider = api.slider(1, 3, budget, v => {
    budget = v;
    if (attempt > budget) attempt = budget;
    updateReadout();
  }, 'Repair budget');
  slider.step = '1';

  api.button('Run qualify plan/apply', () => { attempt = 1; promoted = false; updateReadout(); });
  api.button('Inject repairable fault', () => {
    attempt = attempt < budget ? attempt + 1 : budget;
    promoted = false;
    updateReadout();
  }, true);
  api.button('Promote retained receipt', () => { promoted = true; updateReadout(); }, true);

  function updateReadout() {
    api.log(`qualify attempt=${attempt}/${budget} · oracle=quarantined · receipt=${promoted ? 'retained-project-promotion-evidence@1 PROMOTED' : 'provisional candidate'}`);
  }

  function draw() {
    const rect = api.size();
    const {ctx} = api;
    ctx.fillStyle = '#050a10';
    ctx.fillRect(0, 0, rect.width, rect.height);

    const w = rect.width, h = rect.height;
    const splitX = w * 0.48;

    ctx.fillStyle = '#0d2034';
    ctx.strokeStyle = '#73a7ff';
    ctx.lineWidth = 1.6;
    ctx.fillRect(16, 20, splitX - 24, h - 40);
    ctx.strokeRect(16, 20, splitX - 24, h - 40);
    ctx.textAlign = 'left';
    ctx.fillStyle = '#73a7ff';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText('litai project qualify (ADR 0072)', 28, 44);

    for (let i = 1; i <= 3; i++) {
      const y = 70 + (i - 1) * 64;
      const inBudget = i <= budget;
      const active = i === attempt;
      ctx.fillStyle = !inBudget ? '#071523' : active ? '#143e49' : '#12253a';
      ctx.strokeStyle = !inBudget ? '#ffffff1a' : active ? '#38d6c2' : '#ff8a3d88';
      ctx.lineWidth = active ? 2.5 : 1.2;
      ctx.fillRect(28, y, splitX - 48, 48);
      ctx.strokeRect(28, y, splitX - 48, 48);
      ctx.fillStyle = !inBudget ? '#637b91' : '#f7f0df';
      ctx.font = 'bold 11px ui-monospace, monospace';
      ctx.fillText(`Attempt ${i}/${budget} · ${!inBudget ? 'outside budget' : i < attempt ? 'rejected (bounded repair)' : promoted ? 'accepted' : 'active candidate'}`, 38, y + 28);
    }

    ctx.fillStyle = '#5c2e1f';
    ctx.strokeStyle = '#ff8a3d';
    ctx.fillRect(28, h - 78, splitX - 48, 42);
    ctx.strokeRect(28, h - 78, splitX - 48, 42);
    ctx.fillStyle = '#ff8a3d';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText('Verifier oracle wall: private vectors excluded', 38, h - 53);

    ctx.fillStyle = '#0d2034';
    ctx.strokeStyle = promoted ? '#38d6c2' : '#b7a3f5';
    ctx.lineWidth = promoted ? 2.5 : 1.6;
    ctx.fillRect(splitX + 8, 20, w - splitX - 24, h - 40);
    ctx.strokeRect(splitX + 8, 20, w - splitX - 24, h - 40);
    ctx.fillStyle = promoted ? '#38d6c2' : '#b7a3f5';
    ctx.font = 'bold 12px ui-monospace, monospace';
    ctx.fillText('HTML Receipt Tree Explorer (ADR 0060)', splitX + 20, 44);

    const tree = [
      {indent: 0, label: 'root: authored-qualify-graph', badge: promoted ? 'PROMOTED' : 'CANDIDATE'},
      {indent: 1, label: 'promotion-evidence@1', badge: 'sha256:bound'},
      {indent: 2, label: 'historical-admission@1', badge: 'read-only'},
      {indent: 1, label: 'bounded-repair-controller', badge: `try ${attempt}/${budget}`},
      {indent: 1, label: 'receipt-tree-projector', badge: 'offline-html'}
    ];
    tree.forEach((node, idx) => {
      const y = 76 + idx * 54;
      const nx = splitX + 22 + node.indent * 18;
      const nw = Math.max(80, w - nx - 30);
      const pulse = idx === 0 && promoted ? Math.sin(frame * 0.08) * 2 : 0;
      ctx.fillStyle = idx === 0 && promoted ? '#143e49' : '#12253a';
      ctx.strokeStyle = promoted ? '#38d6c2' : '#73a7ff88';
      ctx.lineWidth = 1.5;
      ctx.fillRect(nx, y + pulse, nw, 38);
      ctx.strokeRect(nx, y + pulse, nw, 38);
      ctx.fillStyle = '#f7f0df';
      ctx.font = '11px ui-monospace, monospace';
      ctx.fillText(`${node.label} [${node.badge}]`, nx + 10, y + 23 + pulse);
    });

    frame++;
    requestAnimationFrame(draw);
  }
  updateReadout();
  draw();
};
