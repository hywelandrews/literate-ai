window.startLab = api => {
  let children = 4;
  let state = 'plan-add';
  let frame = 0;

  const slider = api.slider(1, 8, children, v => {
    children = v;
    updateReadout();
  }, 'Native children');
  slider.step = '1';

  api.button('Plan add', () => { state = 'plan-add'; updateReadout(); }, true);
  api.button('Plan revise', () => { state = 'plan-revise'; updateReadout(); }, true);
  api.button('Apply journal', () => { state = 'committed'; updateReadout(); });
  api.button('Crash & recover', () => { state = 'recovered'; updateReadout(); }, true);

  function updateReadout() {
    api.log(`journal=${state} · children=${children} · wide custody=verified · retained-parent refusal=active`);
  }

  function draw() {
    const rect = api.size();
    const {ctx} = api;
    ctx.fillStyle = '#050a10';
    ctx.fillRect(0, 0, rect.width, rect.height);

    const w = rect.width, h = rect.height;
    const stages = ['plan', 'custody', 'journal', 'commit', 'recover'];
    const activeIdx = state === 'committed' ? 3 : state === 'recovered' ? 4 : 0;
    const stepW = (w - 48 - 4 * 8) / 5;

    stages.forEach((name, idx) => {
      const x = 24 + idx * (stepW + 8);
      const active = idx <= activeIdx && !(state === 'committed' && idx === 4);
      ctx.fillStyle = idx === activeIdx ? '#143e49' : active ? '#0e2f38' : '#0d2034';
      ctx.strokeStyle = idx === activeIdx ? (state === 'recovered' ? '#ff8a3d' : '#38d6c2') : '#ffffff2c';
      ctx.lineWidth = idx === activeIdx ? 2.5 : 1.2;
      ctx.fillRect(x, 26, stepW, 44);
      ctx.strokeRect(x, 26, stepW, 44);
      ctx.fillStyle = '#f7f0df';
      ctx.font = 'bold 11px ui-monospace, monospace';
      ctx.textAlign = 'center';
      ctx.fillText(name, x + stepW / 2, 52);
    });

    const cx = w / 2, cy = h * 0.56;
    const r = Math.min(w, h) * 0.27;
    ctx.fillStyle = '#201b3d';
    ctx.strokeStyle = '#b7a3f5';
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    ctx.arc(cx, cy, 38, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = '#f7f0df';
    ctx.font = 'bold 11px ui-monospace, monospace';
    ctx.fillText('parent', cx, cy - 2);
    ctx.fillStyle = '#b7a3f5';
    ctx.font = '10px ui-monospace, monospace';
    ctx.fillText('protected', cx, cy + 12);

    for (let i = 0; i < children; i++) {
      const a = -Math.PI / 2 + (i * Math.PI * 2) / children + frame * 0.004;
      const x = cx + Math.cos(a) * r;
      const y = cy + Math.sin(a) * r;
      ctx.strokeStyle = state === 'recovered' ? '#ff8a3d88' : '#38d6c288';
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * 38, cy + Math.sin(a) * 38);
      ctx.lineTo(x, y);
      ctx.stroke();

      ctx.fillStyle = state === 'committed' ? '#143e49' : '#12253a';
      ctx.strokeStyle = state === 'recovered' ? '#ff8a3d' : '#38d6c2';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(x, y, 20, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#f7f0df';
      ctx.font = 'bold 10px ui-monospace, monospace';
      ctx.fillText(`C${i + 1}`, x, y + 4);
    }

    ctx.textAlign = 'left';
    ctx.fillStyle = '#9db0c4';
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillText(`litai project native-child ${state === 'committed' ? 'apply' : state === 'recovered' ? 'recover' : state} · ADR 0062/0066`, 24, h - 18);

    frame++;
    requestAnimationFrame(draw);
  }
  updateReadout();
  draw();
};
