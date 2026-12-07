let skillGraphObserver;
let activeSkillView = 'skill-flow-view';
let selectedSkill;

function fitSkillCanvas(canvas) {
  const { clientWidth: width, clientHeight: height } = canvas;
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const ctx = canvas.getContext('2d');
  ctx.scale(ratio, ratio);
  return { ctx, width, height, style: getComputedStyle(canvas) };
}

function drawSkillRadar(canvas, items) {
  const plot = fitSkillCanvas(canvas);
  if (!plot) return;
  const { ctx, width, height, style } = plot;
  const accent = style.getPropertyValue('--chart-accent').trim();
  const cx = width / 2;
  const cy = height / 2;
  const radius = Math.max(12, Math.min((height - 56) / 2, (width - 128) / 2));
  const axes = items.map(
    (_, i) => (i * 2 * Math.PI) / items.length - Math.PI / 2,
  );
  const point = (angle, level) => [
    cx + (Math.cos(angle) * radius * level) / 5,
    cy + (Math.sin(angle) * radius * level) / 5,
  ];

  function polygon(points) {
    ctx.beginPath();
    ctx.moveTo(...points[0]);
    for (const [x, y] of points.slice(1)) ctx.lineTo(x, y);
    ctx.closePath();
  }

  ctx.lineJoin = 'round';
  for (let level = 1; level <= 5; level++) {
    if (axes.length >= 3) polygon(axes.map((angle) => point(angle, level)));
    else {
      ctx.beginPath();
      ctx.arc(cx, cy, (radius * level) / 5, 0, 2 * Math.PI);
    }
    ctx.strokeStyle = level === 5 ? '#646469' : '#3d3d3d';
    ctx.stroke();
  }
  ctx.setLineDash([]);
  ctx.strokeStyle = '#373737';
  for (const angle of axes) {
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(...point(angle, 5));
    ctx.stroke();
  }

  for (const starting of [true, false]) {
    const levels = items.map((item) =>
      Number(starting ? item.dataset.startLevel : item.dataset.level),
    );
    const ratings = axes.map((angle, i) => point(angle, levels[i]));
    ctx.globalAlpha = starting ? 0.35 : 1;
    ctx.setLineDash(starting ? [3, 3] : []);
    ctx.strokeStyle = accent;
    ctx.lineWidth = starting ? 1.5 : 2.3;
    if (axes.length >= 3) {
      polygon(ratings);
      if (!starting) {
        ctx.fillStyle = `${accent}24`;
        ctx.fill();
      }
    } else {
      ctx.beginPath();
      ctx.moveTo(...(axes.length === 1 ? [cx, cy] : ratings[0]));
      ctx.lineTo(...ratings.at(-1));
    }
    ctx.stroke();
    ctx.fillStyle = accent;
    for (const [index, [x, y]] of ratings.entries()) {
      if (!levels[index]) continue;
      ctx.beginPath();
      ctx.arc(x, y, starting ? 2 : 3, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  ctx.globalAlpha = 1;
  ctx.setLineDash([]);

  const fontSize = items.length > 12 ? 9 : items.length > 6 ? 11 : 13;
  ctx.font = `${fontSize}px ${style.getPropertyValue('--font')}`;
  ctx.fillStyle = style.color;
  ctx.textBaseline = 'middle';
  for (const [index, angle] of axes.entries()) {
    const [x, y] = point(angle, 5 + 60 / radius);
    const horizontal = Math.cos(angle);
    ctx.textAlign =
      horizontal < -0.25 ? 'right' : horizontal > 0.25 ? 'left' : 'center';
    const space = Math.min(
      items.length > 12 ? 44 : 76,
      (ctx.textAlign === 'right'
        ? x
        : ctx.textAlign === 'left'
          ? width - x
          : width) - 4,
    );
    // Spread dense labels vertically; full names remain in the levels list.
    const labelY =
      items.length > 6 ? cy + Math.sin(angle) * (height / 2 - 14) : y;
    const name = items[index].querySelector('strong').textContent;
    let label = name;
    while (ctx.measureText(label).width > space && label.length > 1) {
      label = `${label.slice(0, label === name ? -1 : -2)}…`;
    }
    ctx.fillText(label, x, labelY);
  }
}

function layoutSkillFlow(diagram, nodes) {
  function ranks(parents) {
    const cache = new Map();
    function rank(id) {
      if (!nodes.has(id)) return -1;
      if (!cache.has(id))
        cache.set(id, 1 + Math.max(-1, ...parents(nodes.get(id)).map(rank)));
      return cache.get(id);
    }
    return new Map([...nodes.keys()].map((id) => [id, rank(id)]));
  }
  const prerequisites = ranks(({ dataset }) => [dataset.parent]);
  // Forward transfers can guide placement. Backward transfers retain their edge only.
  const columnsBySkill = ranks(({ dataset: { skill, parent, source } }) =>
    prerequisites.get(source) <= prerequisites.get(skill)
      ? [parent, source]
      : [parent],
  );
  const columns = Array.from(
    { length: Math.max(...columnsBySkill.values()) + 1 },
    () => [],
  );
  const ordered = [...nodes.values()].sort(
    (a, b) =>
      Number(b.dataset.status === 'Known') -
      Number(a.dataset.status === 'Known'),
  );
  for (const node of ordered)
    columns[columnsBySkill.get(node.dataset.skill)].push(node);
  const rows = Math.max(...columns.map((column) => column.length));
  const vertical =
    window.matchMedia('(max-width: 600px)').matches ||
    columns.length * 136 + 32 > diagram.clientWidth;
  diagram.dataset.direction = vertical ? 'vertical' : 'horizontal';
  diagram.style.setProperty('--flow-columns', columns.length);
  const rowHeight = Math.max(
    92,
    ...[...nodes.values()].map((node) => node.offsetHeight + 32),
  );
  diagram.style.height = `${Math.max(310, (vertical ? nodes.size : rows) * rowHeight + 24)}px`;
  let position = 0;
  for (const [index, column] of columns.entries()) {
    for (const [row, node] of column.entries()) {
      node.style.left = vertical
        ? '55%'
        : `${(100 * (index + 0.5)) / columns.length}%`;
      node.style.top = vertical
        ? `${12 + (++position - 0.5) * rowHeight}px`
        : `${(100 * (row + 0.5)) / column.length}%`;
    }
  }
}

function drawSkillFlow(canvas, nodes) {
  const plot = fitSkillCanvas(canvas);
  if (!plot) return;
  const { ctx, height, style } = plot;
  const mint = style.getPropertyValue('--chart-accent').trim();
  const line = style.getPropertyValue('--chart-line').trim();
  const bounds = canvas.getBoundingClientRect();
  const rects = new Map(
    [...nodes].map(([id, node]) => [id, node.getBoundingClientRect()]),
  );
  const columns = new Map();
  for (const rect of rects.values()) {
    if (!columns.has(rect.left)) columns.set(rect.left, []);
    columns.get(rect.left).push(rect);
  }

  function bendPoints(x1, y1, x2, y2, direction) {
    // Keep edges that skip a column visible between its cards.
    const points = [];
    const across = [...columns.values()].sort(
      (a, b) => direction * (a[0].left - b[0].left),
    );
    for (const column of across) {
      const left = column[0].left - bounds.left - 4;
      const right = column[0].right - bounds.left + 4;
      if (left <= Math.min(x1, x2) || right >= Math.max(x1, x2)) continue;
      const preferred =
        y1 + ((y2 - y1) * ((left + right) / 2 - x1)) / (x2 - x1);
      const intervals = column.map((rect) => [
        rect.top - bounds.top - 8,
        rect.bottom - bounds.top + 8,
      ]);
      const lane =
        [preferred, ...intervals.flat()]
          .filter(
            (y) =>
              y > 5 &&
              y < height - 5 &&
              intervals.every(([top, bottom]) => y <= top || y >= bottom),
          )
          .sort(
            (a, b) => Math.abs(a - preferred) - Math.abs(b - preferred),
          )[0] ?? preferred;
      points.push(
        [direction === 1 ? left : right, lane],
        [direction === 1 ? right : left, lane],
      );
    }
    return points;
  }

  function connect(from, to, transfer) {
    if (!rects.has(from)) return;
    const start = rects.get(from);
    const end = rects.get(to);
    const sameColumn = Math.abs(start.left - end.left) < 1;
    const backwards = !sameColumn && end.left < start.left;
    const endDirection = backwards || sameColumn ? -1 : 1;
    const x1 = (backwards ? start.left : start.right) - bounds.left;
    const x2 =
      (endDirection === 1 ? end.left : end.right) -
      bounds.left -
      2 * endDirection;
    const { parent, source, status } = nodes.get(to).dataset;
    const port =
      rects.has(parent) && rects.has(source) ? (transfer ? -7 : 8) : 0;
    const y1 =
      start.top +
      start.height / 2 -
      bounds.top +
      (parent === source ? port : 0);
    const y2 = end.top + end.height / 2 - bounds.top + port;
    ctx.strokeStyle = ['Done', 'Known'].includes(status) ? mint : line;
    ctx.lineWidth = transfer ? 1.9 : 1.3;
    ctx.setLineDash(transfer ? [5, 4] : []);
    ctx.beginPath();
    if (canvas.parentElement.dataset.direction === 'vertical') {
      const down = end.top > start.top;
      const direction = down ? 1 : -1;
      const startX = start.left + start.width / 2 - bounds.left + port;
      const endX = end.left + end.width / 2 - bounds.left + port;
      const startY = (down ? start.bottom : start.top) - bounds.top;
      const endY = (down ? end.top : end.bottom) - bounds.top - 2 * direction;
      ctx.moveTo(startX, startY);
      if (Math.abs(endY - startY) < 64) ctx.lineTo(endX, endY);
      else {
        const lane = transfer ? 20 : 8;
        ctx.lineTo(startX, startY + 12 * direction);
        ctx.lineTo(lane, startY + 12 * direction);
        ctx.lineTo(lane, endY - 12 * direction);
        ctx.lineTo(endX, endY - 12 * direction);
        ctx.lineTo(endX, endY);
      }
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.moveTo(endX - 3, endY - 5 * direction);
      ctx.lineTo(endX, endY);
      ctx.lineTo(endX + 3, endY - 5 * direction);
      ctx.stroke();
      return;
    }
    ctx.moveTo(x1, y1);
    if (sameColumn) ctx.bezierCurveTo(x1 + 25, y1, x2 + 25, y2, x2, y2);
    else {
      let [x, y] = [x1, y1];
      for (const [nextX, nextY] of [
        ...bendPoints(x1, y1, x2, y2, endDirection),
        [x2, y2],
      ]) {
        const mid = (x + nextX) / 2;
        ctx.bezierCurveTo(mid, y, mid, nextY, nextX, nextY);
        [x, y] = [nextX, nextY];
      }
    }
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.moveTo(x2 - 5 * endDirection, y2 - 3);
    ctx.lineTo(x2, y2);
    ctx.lineTo(x2 - 5 * endDirection, y2 + 3);
    ctx.stroke();
  }

  for (const [id, node] of nodes) connect(node.dataset.parent, id, false);
  for (const [id, node] of nodes) connect(node.dataset.source, id, true);
}

function mountSkillGraph(root) {
  skillGraphObserver?.disconnect();
  const chart = root.querySelector('#skill-graph');
  const radar = chart?.querySelector('.skill-radar-canvas');
  if (!radar?.getContext('2d')) return;

  const diagram = chart.querySelector('.skill-flow-diagram');
  const wires = diagram.querySelector('canvas');
  const nodes = new Map(
    [...diagram.querySelectorAll('[data-skill]')].map((node) => [
      node.dataset.skill,
      node,
    ]),
  );
  const levels = [...chart.querySelectorAll('.skill-radar-levels li')];
  const switcher = chart.querySelector('.skill-view-switch');
  const buttons = [...switcher.querySelectorAll('button')];

  function select(id) {
    selectedSkill = id;
    for (const [key, node] of nodes)
      node.setAttribute('aria-pressed', String(key === id));
  }

  function draw() {
    if (diagram.clientWidth) layoutSkillFlow(diagram, nodes);
    drawSkillRadar(radar, levels);
    drawSkillFlow(wires, nodes);
  }

  function showView(id) {
    activeSkillView = id;
    for (const button of buttons) {
      const target = button.getAttribute('aria-controls');
      button.setAttribute('aria-pressed', String(target === id));
      document.getElementById(target).hidden = target !== id;
    }
    draw();
  }

  for (const [id, node] of nodes)
    node.addEventListener('click', () => select(id));
  for (const button of buttons)
    button.addEventListener('click', () =>
      showView(button.getAttribute('aria-controls')),
    );
  switcher.hidden = false;
  radar.hidden = false;
  chart.querySelector('#skill-radar-view .skill-graph-legend').hidden = false;
  select(nodes.has(selectedSkill) ? selectedSkill : diagram.dataset.nextSkill);
  showView(activeSkillView);
  skillGraphObserver = new ResizeObserver(draw);
  skillGraphObserver.observe(radar);
  skillGraphObserver.observe(chart.querySelector('.skill-flow-scroll'));
  document.fonts.ready.then(draw);
}

mountSkillGraph(document);
document.body.addEventListener('htmx:afterSwap', (event) => {
  if (event.target.id === 'plan') mountSkillGraph(event.target);
});
