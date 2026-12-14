(() => {
  const q = (selector, root = document) => root.querySelector(selector);
  function shorten(label, max) {
    return label.length <= max ? label : label.slice(0, max - 1) + '…';
  }
  function graph(nodes, edges, dependencyEdges = []) {
    const positions = new Map();
    const depPairs = new Set(dependencyEdges.map(item => `${item.provider}|${item.consumer}`));
    const hasKinds = nodes.some(node => node.kind);
    if (!hasKinds) {
      const dense = nodes.length > 6;
      const rx = dense ? 116 : 105, ry = dense ? 96 : 88, width = dense ? 94 : 108;
      nodes.forEach((node, index) => {
        const angle = Math.PI * 2 * index / nodes.length - Math.PI / 2;
        positions.set(node.id, {x: 160 + Math.cos(angle) * rx, y: 125 + Math.sin(angle) * ry, w: width, h: 40});
      });
      return `<svg class="graph" viewBox="0 0 320 250" role="group" aria-label="Illustrative lesson flow"><defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#637b91"/></marker></defs>${edges.map(edge => {
        const a = positions.get(edge[0]), b = positions.get(edge[1]);
        return `<line class="edge" x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}"/>`;
      }).join('')}${nodes.map(node => {
        const point = positions.get(node.id);
        return `<g class="node${dense ? ' dense' : ''}" data-node="${node.id}" role="button" tabindex="0" aria-label="${node.label}" aria-pressed="false" transform="translate(${point.x - point.w / 2} ${point.y - point.h / 2})"><rect width="${point.w}" height="${point.h}" rx="12"/><text x="${point.w / 2}" y="24" text-anchor="middle">${node.label}</text></g>`;
      }).join('')}</svg>`;
    }
    const inputs = nodes.filter(node => node.kind === 'input');
    const flavors = nodes.filter(node => node.kind === 'flavor');
    const components = nodes.filter(node => node.kind === 'component');
    const rootComponents = components.filter(node => node.root);
    const depComponents = components.filter(node => !node.root);
    const viewW = 460;
    const rows = [
      {items: inputs, y: 34, h: 30, maxW: 96},
      {items: flavors, y: 112, h: 32, maxW: 98},
      ...(depComponents.length ? [{items: depComponents, y: 194, h: 34, maxW: 112}] : []),
      {items: rootComponents.length ? rootComponents : components, y: depComponents.length ? 268 : 210, h: 36, maxW: 150}
    ];
    const viewH = depComponents.length ? 306 : 254;
    rows.forEach(row => {
      const count = row.items.length;
      if (!count) return;
      const gap = count > 5 ? 6 : 8, margin = count > 5 ? 10 : 12;
      const w = Math.min(row.maxW, Math.max(54, Math.floor((viewW - margin * 2 - gap * (count - 1)) / count)));
      const total = count * w + (count - 1) * gap;
      const startX = (viewW - total) / 2;
      row.items.forEach((node, idx) => {
        positions.set(node.id, {x: startX + idx * (w + gap) + w / 2, y: row.y, w, h: row.h});
      });
    });
    const edgeMarkup = edges.map(edge => {
      const a = positions.get(edge[0]), b = positions.get(edge[1]);
      if (!a || !b) return '';
      const isDep = depPairs.has(`${edge[0]}|${edge[1]}`);
      const x1 = a.x, y1 = a.y + a.h / 2, x2 = b.x, y2 = b.y - b.h / 2;
      if (isDep) {
        const midY = (y1 + y2) / 2;
        return `<path class="edge dep-edge" d="M${x1},${y1} C${x1},${midY} ${x2},${midY} ${x2},${y2}" fill="none"/>`;
      }
      return `<line class="edge" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`;
    }).join('');
    const nodeMarkup = nodes.map(node => {
      const point = positions.get(node.id);
      const maxChars = Math.max(8, Math.floor(point.w / 6.6));
      const shown = shorten(node.label.replace(/^Flavor:\s*/, ''), maxChars);
      const classes = ['node', 'dense', `kind-${node.kind}`, node.root ? 'is-root' : ''].filter(Boolean).join(' ');
      return `<g class="${classes}" data-node="${node.id}" data-kind="${node.kind}" role="button" tabindex="0" aria-label="${node.label}" aria-pressed="false" transform="translate(${point.x - point.w / 2} ${point.y - point.h / 2})"><rect width="${point.w}" height="${point.h}" rx="10"/><text x="${point.w / 2}" y="${Math.round(point.h / 2 + 4)}" text-anchor="middle">${shown}</text></g>`;
    }).join('');
    return `<svg class="graph" viewBox="0 0 ${viewW} ${viewH}" role="group" aria-label="Resolved authority graph"><defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0,0 L0,6 L7,3 z" fill="#637b91"/></marker><marker id="dep-arrow" markerWidth="8" markerHeight="8" refX="7" refY="3.5" orient="auto"><path d="M0,0 L0,7 L8,3.5 z" fill="#38d6c2"/></marker></defs>${edgeMarkup}${nodeMarkup}</svg>`;
  }
  function canvas() {
    const element = q('canvas'), ctx = element.getContext('2d');
    function size() {
      const scale = devicePixelRatio || 1, rect = element.getBoundingClientRect();
      const width = Math.max(1, Math.round(rect.width * scale));
      const height = Math.max(1, Math.round(rect.height * scale));
      if (element.width !== width || element.height !== height) {
        element.width = width;
        element.height = height;
      }
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      return rect;
    }
    return {canvas: element, ctx, size};
  }
  function mount(config, start) {
    q('[data-title]').textContent = config.title;
    q('[data-subtitle]').textContent = config.subtitle;
    q('[data-learning]').textContent = config.learning;
    q('[data-level]').textContent = `Lab ${config.level}`;
    const specification = q('[data-spec]');
    config.spec.split(/(?<=\n)/).forEach(line => {
      const span = document.createElement('span');
      span.className = /^#/.test(line) ? 'spec-heading' : /^\d+\./.test(line) ? 'spec-step' : /^- /.test(line) ? 'spec-bullet' : 'spec-text';
      span.textContent = line;
      specification.appendChild(span);
    });
    const harness = config.harness;
    const manifestPath = harness.manifest_path || 'project/litai/literate.project.json';
    const receiptPath = harness.receipt_path || 'project/litai/verification/current.json';
    const inputsRoot = harness.inputs_root || 'project/litai';
    const layoutNote = harness.layout === 'litai-contained' ? 'ADR 0071 litai/ containment' : 'legacy root layout';
    const receiptText = harness.receipt_present
      ? `Read ${receiptPath} for the actual qualification result matching this lock. This preview does not embed or manufacture its receipt. Changing authority makes old evidence stale.`
      : 'No current lifecycle receipt is checked in for this multi-Component lock yet. Run litai build --update-receipt on your host to generate, test and independently accept this graph.';
    const contexts = config.canonical ? [
      ['context', 'Canonical project', `${harness.project} ${harness.version}; framework ${harness.framework_version} (${layoutNote}). All selected project authority is local.`, manifestPath],
      ['authored', 'Resolved Components', `${harness.component_count} actual locked Component(s) and ${harness.dependency_edge_count || 0} dependency edge(s). Graph tiers separate Components, selected Flavors and pinned inputs.`, `Component lock SHA-256 ${harness.lock_sha256}`],
      ['authored', 'Selected Flavors', harness.selected_flavors.join(' · '), 'Exact selections from component.lock.json'],
      ['shared', 'Pinned authoring inputs', `Workflow: ${(harness.workflows || []).join(', ')}; routing: ${(harness.routing_policies || []).join(', ')}. Select graph nodes or inspect complete source below.`, `${inputsRoot}/skills · ${inputsRoot}/workflows · ${inputsRoot}/routing`],
      ['shared', 'Retained source boundary', 'This initial implementation is authored retained input. HTML assembly does not claim model generation. Rebuild must independently validate and accept it.', 'project/retained-input'],
      [harness.receipt_present ? 'context' : 'unselected', 'Lifecycle evidence', receiptText, receiptPath]
    ] : [
      ['authored', 'Language choice', harness.language_selection, 'main.js'],
      ['shared', 'Shared implementation', 'Browser canvas, controls, source inspector and common styling are bundled, authored support.', 'labs/shared/lab-runtime.js · labs/shared/lab.css'],
      ['shared', 'HTML assembly', 'The Python builder inlines authored sources. It does not generate JavaScript from the specification.', 'labs/scripts/build_labs.py'],
      ['context', 'Project registration', `${harness.project} ${harness.version}: documentation root ${harness.documentation_root ? 'yes' : 'no'}; canonical Component root ${harness.component_root ? 'yes' : 'no'}. This describes this lab, not the whole framework.`, 'literate.project.json'],
      ['unselected', 'Flavor selection: none', 'The catalog contains lang-javascript, targeting Node.js 20+. It was not selected for this browser lab; its existence does not establish compatibility or a resolved contribution.', harness.available_flavor],
      ['unselected', 'Lifecycle evidence: absent', 'This bundle supplies no Component lock, selected skill/workflow/routing graph, generator-run evidence or independent lifecycle receipt. They are not hidden inputs.', 'Documentation example only']
    ];
    contexts.forEach(([kind, title, text, source]) => {
      const card = document.createElement('article');
      card.className = `harness-card ${kind}`;
      const heading = document.createElement('h3'); heading.textContent = title;
      const description = document.createElement('p'); description.textContent = text;
      const origin = document.createElement('code'); origin.textContent = source;
      card.append(heading, description, origin);
      q('[data-harness]').appendChild(card);
    });
    q('[data-spec-details]').open = config.level === '00';
    const depCount = harness.dependency_edge_count || 0;
    q('[data-inventory]').textContent = config.canonical
      ? (depCount > 0
        ? `${harness.component_count} resolved Component(s) · ${depCount} dependency edge(s) · ${harness.selected_flavors.length} selected Flavors · pinned skills/workflow/routing. These are different node kinds.`
        : `${harness.component_count} resolved Component(s) · ${harness.selected_flavors.length} selected Flavors · pinned skills/workflow/routing. These are different node kinds.`)
      : `1 authored lab specification · ${config.nodes.length} illustrative roles. No resolved Component DAG is supplied.`;
    const container = q('[data-graph]');
    container.innerHTML = graph(config.nodes, config.edges, config.dependency_edges || []);
    if (config.canonical) container.querySelector('svg').setAttribute('aria-label', 'Resolved authority graph');
    function select(event) {
      const node = event.target.closest('.node');
      if (!node) return;
      if (event.type === 'keydown') {
        if (!['Enter', ' '].includes(event.key)) return;
        event.preventDefault();
      }
      container.querySelectorAll('.node').forEach(element => {
        element.classList.toggle('active', element === node);
        element.setAttribute('aria-pressed', String(element === node));
      });
      q('[data-authority]').textContent = config.nodes.find(item => item.id === node.dataset.node).detail;
      q('.flash').classList.add('on');
      setTimeout(() => q('.flash').classList.remove('on'), 180);
    }
    container.addEventListener('click', select);
    container.addEventListener('keydown', select);
    const sourceList = q('[data-sources]');
    config.sources.forEach(source => {
      const details = document.createElement('details');
      details.dataset.sourcePath = source.path;
      const summary = document.createElement('summary');
      summary.textContent = source.path;
      const identity = document.createElement('p');
      identity.className = 'source-identity';
      identity.textContent = `SHA-256 ${source.sha256}`;
      const pre = document.createElement('pre');
      pre.className = 'spec source';
      pre.textContent = source.content;
      details.append(summary, identity, pre);
      sourceList.appendChild(details);
    });
    const api = {
      ...canvas(), controls: q('[data-controls]'), readout: q('[data-readout]'),
      log: value => q('[data-readout]').textContent = value,
      status: value => {
        let status = q('[data-media-status]');
        if (!status) {
          status = document.createElement('p'); status.dataset.mediaStatus = '';
          status.setAttribute('role', 'status'); api.controls.appendChild(status);
        }
        status.textContent = value;
      },
      button: (label, action, secondary = false) => {
        const button = document.createElement('button');
        button.textContent = label;
        button.className = secondary ? 'secondary' : '';
        button.onclick = action;
        api.controls.appendChild(button);
        return button;
      },
      slider: (min, max, value, action, name = null) => {
        const input = document.createElement('input');
        input.type = 'range'; input.min = min; input.max = max; input.value = value;
        if (name) input.setAttribute('aria-label', name);
        input.oninput = () => action(+input.value);
        if (name) {
          const label = document.createElement('label');
          label.className = 'range-control'; label.append(document.createTextNode(name), input);
          api.controls.appendChild(label);
        } else api.controls.appendChild(input);
        return input;
      },
      audio: () => new (window.AudioContext || window.webkitAudioContext)()
    };
    start(api);
  }
  window.LitLab = {mount};
})();
