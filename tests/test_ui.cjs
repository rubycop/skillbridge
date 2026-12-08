const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

function loadScript(name, elements = {}) {
  const listeners = {};
  function addEventListener(name, handler) {
    (listeners[name] ??= []).push(handler);
  }
  const document = {
    querySelector: (selector) => elements[selector] ?? null,
    querySelectorAll: () => [],
    addEventListener,
    body: { addEventListener },
  };
  const context = vm.createContext({
    Event,
    setTimeout,
    clearTimeout,
    document,
    listeners,
    window: { devicePixelRatio: 1, addEventListener() {} },
    getComputedStyle: () => ({
      getPropertyValue: (key) =>
        key === '--chart-accent' ? '#2fe07a' : '#929298',
    }),
  });
  vm.runInContext(
    fs.readFileSync(path.join(__dirname, '../src/bridge/static', name), 'utf8'),
    context,
  );
  return context;
}

function pathViewsFixture(startMonth = 1) {
  function control(dataset) {
    return {
      dataset,
      listeners: {},
      addEventListener(name, handler) {
        this.listeners[name] = handler;
      },
      setAttribute(name, value) {
        this[name] = value;
      },
      focus() {
        this.focused = true;
      },
      click() {
        this.listeners.click();
      },
    };
  }
  const buttons = ['list', 'calendar'].map((pathView) => control({ pathView }));
  const controls = { hidden: true, querySelectorAll: () => buttons };
  const navigation = Array.from({ length: 3 }, (_, month) =>
    [-1, 1].map((step) =>
      Object.assign(control({ calendarStep: String(step) }), {
        disabled: month + step < 0 || month + step > 2,
      }),
    ),
  );
  const months = navigation.map((buttons, index) => ({
    hidden: index !== startMonth,
    querySelector: () => buttons.find((button) => !button.disabled),
  }));
  const calendar = {
    hidden: true,
    dataset: { startMonth: String(startMonth) },
    querySelectorAll: (selector) =>
      selector === '[data-calendar-month]' ? months : navigation.flat(),
  };
  const list = { hidden: false };
  const path = {
    dataset: {},
    querySelector: (selector) =>
      ({
        '[data-path-switch]': controls,
        '#path-list': list,
        '#path-calendar': calendar,
      })[selector],
  };
  const root = {
    id: 'plan',
    querySelector: (selector) => (selector === '#learning-path' ? path : null),
    querySelectorAll: () => [],
  };
  return { root, path, buttons, controls, calendar, list, months, navigation };
}

test('learning path toggles views, saves the choice and restores it after a plan swap', () => {
  const context = loadScript('ui.js');
  const saved = new Map();
  context.window.localStorage = {
    getItem: (key) => saved.get(key),
    setItem: (key, value) => saved.set(key, value),
  };
  const first = pathViewsFixture();
  context.mountPathViews(first.root);
  assert.equal(first.controls.hidden, false);
  assert.equal(first.list.hidden, false);
  assert.equal(first.calendar.hidden, true);
  assert.equal(first.buttons[0]['aria-pressed'], 'true');
  first.buttons[1].click();
  assert.equal(first.list.hidden, true);
  assert.equal(first.calendar.hidden, false);
  assert.equal(first.buttons[0]['aria-pressed'], 'false');
  assert.equal(first.buttons[1]['aria-pressed'], 'true');
  assert.equal(saved.get('learning-path-view'), 'calendar');
  const click = first.buttons[1].listeners.click;
  context.mountPathViews(first.root);
  assert.equal(first.buttons[1].listeners.click, click);

  const swapped = pathViewsFixture(2);
  context.listeners['htmx:afterSwap'][0]({ target: swapped.root });
  assert.equal(swapped.list.hidden, true);
  assert.equal(swapped.calendar.hidden, false);
  assert.deepEqual(
    swapped.months.map((month) => month.hidden),
    [true, true, false],
  );
  swapped.buttons[0].click();
  assert.equal(swapped.list.hidden, false);
  assert.equal(swapped.buttons[0]['aria-pressed'], 'true');
  assert.equal(saved.get('learning-path-view'), 'list');
  const reload = pathViewsFixture();
  context.mountPathViews(reload.root);
  assert.equal(reload.calendar.hidden, true);
});

test('learning path tolerates blocked storage and invalid saved values', () => {
  const context = loadScript('ui.js');
  for (const storage of [
    {
      getItem() {
        throw new Error('blocked');
      },
      setItem() {
        throw new Error('blocked');
      },
    },
    { getItem: () => 'invalid', setItem() {} },
  ]) {
    context.window.localStorage = storage;
    const fixture = pathViewsFixture();
    context.mountPathViews(fixture.root);
    assert.equal(fixture.list.hidden, false);
    assert.doesNotThrow(() => fixture.buttons[1].click());
    assert.equal(fixture.calendar.hidden, false);
  }
});

test('calendar navigation starts on the next session month and stops at both ends', () => {
  const context = loadScript('ui.js');
  const fixture = pathViewsFixture();
  context.mountPathViews(fixture.root);
  fixture.navigation[1][0].click();
  assert.deepEqual(
    fixture.months.map((month) => month.hidden),
    [false, true, true],
  );
  assert.equal(fixture.navigation[0][1].focused, true);
  fixture.navigation[0][0].click();
  assert.equal(fixture.months[0].hidden, false);
  fixture.navigation[0][1].click();
  fixture.navigation[1][1].click();
  assert.deepEqual(
    fixture.months.map((month) => month.hidden),
    [true, true, false],
  );
  assert.equal(fixture.navigation[2][0].focused, true);
  fixture.navigation[2][1].click();
  assert.equal(fixture.months[2].hidden, false);
});

test('calendar more button expands and collapses only its day, including after a swap', () => {
  const { listeners } = loadScript('ui.js');
  function day(count) {
    const chips = Array.from({ length: count }, () => ({ hidden: true }));
    return {
      chips,
      dataset: { calendarMore: String(count) },
      'aria-expanded': 'false',
      textContent: `+${count} more`,
      getAttribute(name) {
        return this[name];
      },
      setAttribute(name, value) {
        this[name] = value;
      },
      closest(selector) {
        assert.equal(selector, '.calendar-day');
        return {
          querySelectorAll(selector) {
            assert.equal(selector, '[data-calendar-extra]');
            return chips;
          },
        };
      },
    };
  }
  const first = day(24);
  const other = day(1);
  const click = (button) => {
    for (const handler of listeners.click)
      handler({
        target: {
          closest: (selector) =>
            selector === '[data-calendar-more]' ? button : null,
        },
      });
  };
  for (const button of [first, day(4)]) {
    click(button);
    assert.equal(button['aria-expanded'], 'true');
    assert.equal(button.textContent, 'Show fewer');
    assert.ok(button.chips.every((chip) => !chip.hidden));
    assert.ok(other.chips.every((chip) => chip.hidden));
    click(button);
    assert.equal(button['aria-expanded'], 'false');
    assert.equal(button.textContent, `+${button.dataset.calendarMore} more`);
    assert.ok(button.chips.every((chip) => chip.hidden));
  }
});

test('saved-time tooltip dismisses with Escape and reopens on hover or keyboard focus', () => {
  let dismissed = false;
  const help = {
    setAttribute(name) {
      assert.equal(name, 'data-tooltip-dismissed');
      dismissed = true;
    },
    removeAttribute(name) {
      assert.equal(name, 'data-tooltip-dismissed');
      dismissed = false;
    },
  };
  const { listeners } = loadScript('ui.js', {
    '.metric-help:is(:hover, :focus-within)': help,
  });
  const target = {
    closest: (selector) => (selector === '.metric-help' ? help : null),
  };
  for (const name of ['pointerover', 'focusin']) {
    for (const handler of listeners.keydown) handler({ key: 'Enter', target });
    assert.equal(dismissed, false);
    for (const handler of listeners.keydown) handler({ key: 'Escape', target });
    assert.equal(dismissed, true);
    for (const handler of listeners[name]) {
      handler({ target });
    }
    assert.equal(dismissed, false);
  }
});

test('flow lines and arrowheads follow the destination status and preserve transfer dashes', () => {
  const { drawSkillFlow } = loadScript('skill-graph.js');
  for (const direction of ['horizontal', 'vertical']) {
    for (const status of ['Known', 'Done', 'Learn', 'Bridge', 'Refresh']) {
      const strokes = [];
      let dash = [];
      const ctx = {
        scale() {},
        beginPath() {},
        moveTo() {},
        lineTo() {},
        bezierCurveTo() {},
        setLineDash(value) {
          dash = [...value];
        },
        stroke() {
          strokes.push({ color: this.strokeStyle, dash });
        },
      };
      const canvas = {
        clientWidth: 400,
        clientHeight: 300,
        parentElement: { dataset: { direction } },
        getContext: () => ctx,
        getBoundingClientRect: () => ({ left: 0, top: 0 }),
      };
      const nodes = new Map([
        [
          'source',
          {
            dataset: { status: 'Known' },
            getBoundingClientRect: () => ({
              left: 40,
              right: 120,
              top: 20,
              bottom: 60,
              width: 80,
              height: 40,
            }),
          },
        ],
        [
          'target',
          {
            dataset: { parent: 'source', source: 'source', status },
            getBoundingClientRect: () => ({
              left: 240,
              right: 320,
              top: 180,
              bottom: 220,
              width: 80,
              height: 40,
            }),
          },
        ],
      ]);
      drawSkillFlow(canvas, nodes);
      assert.equal(strokes.length, 4);
      assert.ok(
        strokes.every(
          ({ color }) =>
            color ===
            (['Known', 'Done'].includes(status) ? '#2fe07a' : '#929298'),
        ),
      );
      assert.deepEqual(
        strokes.map(({ dash }) => dash),
        [[], [], [5, 4], []],
      );
    }
  }
});

test('flow nodes keep selection across plan swaps', () => {
  const context = loadScript('skill-graph.js');
  context.ResizeObserver = class {
    observe() {}
    disconnect() {}
  };
  context.document.fonts = { ready: { then() {} } };
  const control = (dataset = {}) => ({
    dataset,
    hidden: true,
    listeners: {},
    setAttribute(name, value) {
      this[name] = value;
    },
    getAttribute(name) {
      return this[name];
    },
    addEventListener(name, handler) {
      this.listeners[name] = handler;
    },
  });
  function graph(nextSkill = 'b') {
    const nodes = ['a', 'b'].map((skill) => control({ skill }));
    const views = ['skill-radar-view', 'skill-flow-view'].map(() => control());
    const buttons = ['skill-radar-view', 'skill-flow-view'].map((id) => {
      const button = control();
      button['aria-controls'] = id;
      return button;
    });
    context.document.getElementById = (id) =>
      views[id === 'skill-radar-view' ? 0 : 1];
    const diagram = {
      dataset: { nextSkill },
      clientWidth: 0,
      querySelectorAll: () => nodes,
      querySelector: () => ({}),
    };
    const switcher = { querySelectorAll: () => buttons };
    const selectors = {
      '.skill-radar-canvas': { getContext: () => ({}) },
      '.skill-flow-diagram': diagram,
      '.skill-view-switch': switcher,
      '.skill-flow-scroll': {},
      '#skill-radar-view .skill-graph-legend': {},
    };
    const chart = {
      querySelector: (selector) => selectors[selector],
      querySelectorAll: () => [],
    };
    return { id: 'plan', querySelector: () => chart, nodes };
  }
  const first = graph();
  context.mountSkillGraph(first);
  assert.equal(first.nodes[1]['aria-pressed'], 'true');
  first.nodes[0].listeners.click();
  assert.equal(first.nodes[0]['aria-pressed'], 'true');
  assert.equal(first.nodes[1]['aria-pressed'], 'false');
  const swapped = graph('b');
  context.listeners['htmx:afterSwap'][0]({ target: swapped });
  assert.equal(swapped.nodes[0]['aria-pressed'], 'true');
  assert.equal(swapped.nodes[1]['aria-pressed'], 'false');
  // A path with no next session and no saved selection starts with no node selected.
  vm.runInContext('selectedSkill = "removed"', context);
  const known = graph('');
  context.mountSkillGraph(known);
  assert.ok(known.nodes.every((node) => node['aria-pressed'] === 'false'));
  known.nodes[0].listeners.click();
  assert.equal(known.nodes[0]['aria-pressed'], 'true');
});

test('route initialization scrolls only its region to the current stage', () => {
  const { mountRoute } = loadScript('ui.js');
  const current = { getBoundingClientRect: () => ({ top: 360 }) };
  const route = {
    scrollTop: 0,
    querySelector: () => current,
    getBoundingClientRect: () => ({ top: 100 }),
  };
  mountRoute({ querySelector: () => route });
  assert.equal(route.scrollTop, 260);
  const focused = { getBoundingClientRect: () => ({ top: 480 }) };
  route.querySelector = (selector) =>
    selector.includes('aria-current') ? focused : current;
  mountRoute({ querySelector: () => route });
  assert.equal(route.scrollTop, 380);
  route.querySelector = () => null;
  mountRoute({ querySelector: () => route });
  assert.equal(route.scrollTop, 380);
  assert.doesNotThrow(() => mountRoute({ querySelector: () => null }));
});

test('session and gap explanations expand and toggle their own notes', () => {
  for (const id of ['note-session-12', 'note-12']) {
    const { document, listeners } = loadScript('ui.js');
    const button = {
      getAttribute: () => id,
      setAttribute(name, value) {
        this[name] = value;
      },
    };
    const note = {
      id,
      hidden: true,
      querySelector: (selector) =>
        selector === '[data-note-loaded]' ? {} : null,
      querySelectorAll: () => [],
    };
    document.querySelector = (selector) => {
      assert.equal(selector, `[data-explain][aria-controls="${id}"]`);
      return button;
    };
    document.getElementById = () => note;
    listeners['htmx:afterSwap'][0]({ target: note });
    assert.equal(note.hidden, false);
    assert.equal(button['aria-expanded'], 'true');
    let prevented = false;
    listeners.click[2]({
      target: { closest: () => button },
      preventDefault() {
        prevented = true;
      },
      stopPropagation() {},
    });
    assert.equal(prevented, true);
    assert.equal(note.hidden, true);
    assert.equal(button['aria-expanded'], 'false');
  }
});

function profileFixture({ editor = false } = {}) {
  const context = loadScript('ui.js');
  let focused;
  const control = (value = '') => ({
    value,
    checked: false,
    dataset: {},
    listeners: {},
    addEventListener(name, handler) {
      (this.listeners[name] ??= []).push(handler);
    },
    dispatchEvent(event) {
      (this.listeners[event.type] ?? []).forEach((handler) => handler(event));
      if (event.bubbles) form.emit(event.type, { target: this });
    },
    emit(type, properties = {}) {
      this.dispatchEvent({ type, ...properties });
    },
    setAttribute(name, value) {
      this[name] = value;
    },
    getAttribute(name) {
      return this[name];
    },
    removeAttribute(name) {
      delete this[name];
    },
    setCustomValidity(message) {
      this.message = message;
    },
    checkValidity() {
      const valid = !this.message && (!this.required || Boolean(this.value));
      if (!valid) form.emit('invalid', { target: this });
      return valid;
    },
    reportValidity() {
      this.checkValidity();
      focused = this;
    },
    focus() {
      focused = this;
    },
  });
  const errors = {};
  const name = Object.assign(control('Demo'), { name: 'name', required: true });
  const goal = Object.assign(control('Data analyst'), {
    name: 'goal_value',
    required: true,
  });
  const skill = Object.assign(control('JavaScript'), { name: 'skill' });
  const skills = [skill];
  const kinds = ['role', 'stack', 'project'].map(control);
  kinds.forEach((kind, index) => {
    let checked = index === 0;
    Object.defineProperty(kind, 'checked', {
      get: () => checked,
      set(value) {
        checked = value;
        if (value)
          kinds
            .filter((other) => other !== kind)
            .forEach((other) => {
              other.checked = false;
            });
      },
    });
  });
  const card = Object.assign(control(), { dataset: { role: 'AI engineer' } });
  const requirements = ['AI engineer', 'Data analyst'].map((roleSkills) => ({
    dataset: { roleSkills },
  }));
  const panels = [0, 1].map((step) => ({
    dataset: { profileStep: String(step) },
    heading: control(),
    querySelector() {
      return this.heading;
    },
    querySelectorAll(selector) {
      return selector === 'input, select'
        ? step === 0
          ? [name, ...skills]
          : [goal]
        : step === 0
          ? skills
          : [goal];
    },
  }));
  const next = Object.assign(control(), { dataset: { step: '1' } });
  const back = Object.assign(control(), { dataset: { step: '0' } });
  const submit = {};
  const label = {};
  const roleChoices = {};
  const form = Object.assign(control(), {
    closest: () => (editor ? { open: true } : null),
    querySelector: (selector) =>
      ({
        '[name="goal_value"]': goal,
        '[data-step-submit]': submit,
        '[data-goal-label]': label,
        '[data-role-choices]': roleChoices,
        '[name="goal_kind"]:checked': kinds.find((kind) => kind.checked),
      })[selector],
    querySelectorAll: (selector) =>
      ({
        '[data-profile-step]': panels,
        '[name="goal_kind"]': kinds,
        '[data-role]': [card],
        '[data-role-skills]': requirements,
        '[data-step]': [next, back],
        '[name="skill"], [name="goal_value"]': [...skills, goal],
        'input, select': [name, ...skills, goal],
      })[selector] ?? [],
  });
  function attach(input, step) {
    input.form = form;
    input.closest = () => panels[step];
    input.setAttribute(
      'aria-describedby',
      `error-${Object.keys(errors).length}`,
    );
    errors[input.getAttribute('aria-describedby')] = {};
    return input;
  }
  [name, skill].forEach((input) => attach(input, 0));
  attach(goal, 1);
  const lists = {
    'role-names': {
      options: ['Data analyst', 'AI engineer'].map((value) => ({ value })),
    },
    'skill-names': {
      options: ['JavaScript', 'React.js'].map((value) => ({ value })),
    },
  };
  lists['goal-options'] = {
    options: [...lists['role-names'].options, ...lists['skill-names'].options],
  };
  context.document.getElementById = (id) => lists[id] ?? errors[id];
  const root = { querySelector: () => null, querySelectorAll: () => [form] };
  context.mountProfiles(root);
  return {
    context,
    control,
    form,
    goal,
    skill,
    skills,
    kinds,
    card,
    requirements,
    panels,
    next,
    back,
    submit,
    label,
    roleChoices,
    errors,
    lists,
    attach,
    root,
    focused: () => focused,
    kind(value) {
      kinds.find((kind) => kind.value === value).checked = true;
      kinds.find((kind) => kind.value === value).emit('change');
    },
    error(input) {
      return errors[input.getAttribute('aria-describedby')];
    },
  };
}

test('two steps validate before advancing, focus headings and leave final Enter to submit', () => {
  const f = profileFixture({ editor: true });
  assert.equal(f.panels[0].hidden, false);
  assert.equal(f.panels[1].hidden, true);
  assert.equal(f.submit.hidden, true);
  f.skill.value = 'Ruby';
  f.next.emit('click');
  assert.equal(f.panels[0].hidden, false);
  assert.equal(f.focused(), f.skill);
  assert.equal(f.skill['aria-invalid'], 'true');
  assert.equal(
    f.error(f.skill).textContent,
    'Ruby is not in the skill graph. Pick a skill from the list.',
  );
  f.skill.value = '';
  f.next.emit('click');
  assert.equal(f.panels[1].hidden, false);
  assert.equal(f.submit.hidden, false);
  assert.equal(f.focused(), f.panels[1].heading);
  f.form.emit('keydown', {
    key: 'Enter',
    target: { tagName: 'INPUT' },
    preventDefault() {
      assert.fail('final step must submit');
    },
  });
  f.back.emit('click');
  assert.equal(f.focused(), f.panels[0].heading);
  f.form.emit('keydown', {
    key: 'Enter',
    defaultPrevented: true,
    target: { tagName: 'INPUT' },
    preventDefault() {
      assert.fail('dropdown already handled Enter');
    },
  });
  assert.equal(f.panels[0].hidden, false);
  f.form.emit('keydown', {
    key: 'Enter',
    target: { tagName: 'INPUT', getAttribute: () => 'false' },
    preventDefault() {},
  });
  assert.equal(f.panels[1].hidden, false);
});

test('blur and change validate exact case-insensitive names, including newly added rows', () => {
  const f = profileFixture();
  const dynamic = f.attach(
    Object.assign(f.control('Ruby'), { name: 'skill' }),
    0,
  );
  f.skills.push(dynamic);
  f.form.emit('blur', { target: dynamic });
  assert.equal(dynamic['aria-invalid'], 'true');
  assert.equal(f.error(dynamic).hidden, false);
  dynamic.value = ' javascript ';
  f.form.emit('input', { target: dynamic });
  assert.equal(dynamic['aria-invalid'], 'false');
  assert.equal(dynamic.message, '');
  assert.equal(f.error(dynamic).hidden, true);
  dynamic.value = 'Java';
  f.form.emit('change', { target: dynamic });
  assert.equal(dynamic['aria-invalid'], 'true');
  dynamic.value = '  ';
  f.form.emit('input', { target: dynamic });
  assert.equal(dynamic.message, '');
  f.context.mountProfiles(f.root);
  assert.equal(f.form.listeners.blur.length, 1);
});

test('goal kind controls validation, suggestions, popular cards and requirements', () => {
  const f = profileFixture();
  assert.equal(f.label.textContent, 'Choose desired role');
  assert.equal(f.roleChoices.hidden, false);
  f.goal.value = 'Ruby';
  f.form.emit('blur', { target: f.goal });
  assert.equal(f.goal['aria-invalid'], 'true');
  assert.equal(
    f.error(f.goal).textContent,
    'Ruby is not a known role. Pick a role from the list.',
  );
  f.goal.value = 'data ANALYST';
  f.form.emit('change', { target: f.goal });
  assert.equal(f.goal.message, '');
  assert.equal(f.goal.value, 'Data analyst');
  f.goal.emit('input');
  assert.equal(f.requirements[1].hidden, false);
  f.kind('stack');
  assert.equal(f.roleChoices.hidden, true);
  assert.equal(f.goal.dataset.suggestions, 'skill-names');
  assert.match(f.goal.message, /skill graph/);
  f.goal.value = 'react.JS';
  f.form.emit('input', { target: f.goal });
  assert.equal(f.goal.message, '');
  f.goal.value = 'Build anything';
  f.kind('project');
  assert.equal(f.goal.message, '');
  assert.equal(f.goal.dataset.suggestions, 'goal-options');
  f.kind('role');
  f.card.emit('click');
  assert.equal(f.goal.value, 'AI engineer');
  assert.equal(f.goal.message, '');
  assert.equal(f.card['aria-pressed'], 'true');
  assert.equal(f.requirements[0].hidden, false);
});

test('submit catches unblurred unknown values and returns to the invalid step', () => {
  const f = profileFixture();
  f.next.emit('click');
  f.skill.value = 'Ruby';
  let prevented = false;
  f.form.emit('submit', {
    preventDefault() {
      prevented = true;
    },
    stopImmediatePropagation() {},
  });
  assert.equal(prevented, true);
  assert.equal(f.panels[0].hidden, false);
  assert.equal(f.focused(), f.skill);
  f.skill.value = 'JavaScript';
  f.goal.value = 'Unknown role';
  f.form.emit('submit', { preventDefault() {}, stopImmediatePropagation() {} });
  assert.equal(f.panels[1].hidden, false);
  assert.equal(f.focused(), f.goal);
  f.goal.value = 'AI engineer';
  f.form.emit('submit', {
    preventDefault() {
      assert.fail('known goal should submit');
    },
  });
});

test('dropdown selection clears errors and switches its source with the goal kind', () => {
  const f = profileFixture();
  const { context, goal } = f;
  goal.list = f.lists['role-names'];
  goal.before = () => {};
  goal.getBoundingClientRect = () => ({ top: 100, bottom: 140 });
  const elements = [];
  context.document.createElement = () => {
    const element = Object.assign(f.control(), {
      classList: { toggle() {} },
      append(...children) {
        this.children = children;
      },
      replaceChildren(...children) {
        this.children = children;
      },
      scrollIntoView() {},
    });
    elements.push(element);
    return element;
  };
  vm.runInContext(
    fs.readFileSync(
      path.join(__dirname, '../src/bridge/static/dropdown.js'),
      'utf8',
    ),
    context,
  );
  context.enhanceSuggestions({ querySelectorAll: () => [goal] });
  const menu = elements[1];
  goal.value = '';
  goal.emit('focus');
  assert.equal(goal['aria-expanded'], 'true');
  goal.emit('keydown', { key: 'ArrowDown', preventDefault() {} });
  goal.emit('keydown', { key: 'Enter', preventDefault() {} });
  assert.equal(goal.value, 'Data analyst');
  assert.equal(menu.hidden, true);
  assert.equal(goal['aria-activedescendant'], undefined);
  goal.value = '';
  goal.emit('focus');
  f.card.emit('click');
  assert.equal(menu.hidden, true);
  assert.equal(goal['aria-expanded'], 'false');
  f.kind('stack');
  assert.equal(goal['aria-invalid'], 'true');
  goal.value = '';
  goal.emit('focus');
  assert.deepEqual(
    Array.from(menu.children, (option) => option.textContent),
    ['JavaScript', 'React.js'],
  );
  goal.emit('keydown', { key: 'ArrowDown', preventDefault() {} });
  goal.emit('keydown', { key: 'Enter', preventDefault() {} });
  assert.equal(goal.value, 'JavaScript');
  assert.equal(goal.message, '');
  for (const close of [
    () => goal.emit('keydown', { key: 'Escape', preventDefault() {} }),
    () => goal.emit('blur'),
  ]) {
    goal.emit('focus');
    assert.equal(goal['aria-expanded'], 'true');
    close();
    assert.equal(goal['aria-expanded'], 'false');
  }
  f.kind('project');
  goal.value = '';
  goal.emit('focus');
  assert.deepEqual(
    Array.from(menu.children, (option) => option.textContent),
    ['Data analyst', 'AI engineer', 'JavaScript', 'React.js'],
  );
});

test('star ratings sync independent rows, support Home/End and mount after HTMX only once', () => {
  const context = loadScript('ui.js');
  let focused;
  const rows = [0, 1].map(() => {
    const level = { value: '3' };
    const remove = {
      hidden: true,
      addEventListener(name, handler) {
        this[name] = handler;
      },
    };
    const group = {
      dataset: {},
      listeners: {},
      addEventListener(name, handler) {
        (this.listeners[name] ??= []).push(handler);
      },
    };
    const radios = [1, 2, 3, 4, 5].map((value) => ({
      value: String(value),
      focus() {
        focused = this;
      },
      dispatchEvent() {
        group.listeners.change.forEach((handler) => handler());
      },
    }));
    radios.forEach((radio) => {
      let checked = radio.value === '3';
      Object.defineProperty(radio, 'checked', {
        get: () => checked,
        set(value) {
          checked = value;
          if (value)
            radios
              .filter((other) => other !== radio)
              .forEach((other) => {
                other.checked = false;
              });
        },
      });
    });
    const add = {
      focus() {
        focused = this;
      },
    };
    const row = {
      querySelector: (selector) =>
        selector === '[name="level"]' ? level : remove,
      closest: () => ({ querySelector: () => add }),
      remove() {
        this.removed = true;
      },
    };
    group.closest = () => row;
    group.querySelectorAll = () => radios;
    return { group, row, radios, level, remove, add };
  });
  const root = {
    id: 'skill-rows',
    querySelector: () => null,
    querySelectorAll: (selector) =>
      selector === '.levels' ? rows.map(({ group }) => group) : [],
  };
  context.listeners['htmx:afterSwap'][0]({ target: root });
  context.mountLevels(root);
  assert.equal(rows[0].group.listeners.change.length, 1);
  assert.equal(rows[0].remove.hidden, false);
  rows[0].radios[3].checked = true;
  rows[0].radios[3].dispatchEvent();
  assert.equal(rows[0].level.value, '4');
  assert.equal(rows[1].level.value, '3');
  for (const [key, value] of [
    ['Home', '1'],
    ['End', '5'],
  ]) {
    let prevented = false;
    rows[0].group.listeners.keydown[0]({
      key,
      preventDefault() {
        prevented = true;
      },
    });
    assert.equal(prevented, true);
    assert.equal(rows[0].level.value, value);
    assert.equal(focused.value, value);
  }
  rows[0].group.listeners.keydown[0]({
    key: 'ArrowRight',
    preventDefault() {
      assert.fail('native radio navigation');
    },
  });
  rows[0].remove.click();
  assert.equal(rows[0].row.removed, true);
  assert.equal(focused, rows[0].add);
});

test('delete confirmation focuses Cancel and restores its icon button on cancel', () => {
  const { listeners } = loadScript('ui.js');
  let focused;
  const button = {
    setAttribute(name, value) {
      this[name] = value;
    },
    focus() {
      focused = 'delete';
    },
  };
  const cancel = {
    focus() {
      focused = 'cancel';
    },
  };
  const form = { hidden: true, querySelector: () => cancel };
  const summary = { hidden: false };
  const elements = {
    '[data-delete-profile]': button,
    '.delete-profile-form': form,
    '.saved-profile-row': summary,
  };
  const row = { querySelector: (selector) => elements[selector] };
  for (const control of [button, cancel]) {
    control.closest = () => row;
    control.hasAttribute = () => control === button;
  }
  const click = (control) =>
    listeners.click[0]({ target: { closest: () => control } });
  click(button);
  assert.equal(form.hidden, false);
  assert.equal(summary.hidden, true);
  assert.equal(button['aria-expanded'], 'true');
  assert.equal(focused, 'cancel');
  click(cancel);
  assert.equal(form.hidden, true);
  assert.equal(summary.hidden, false);
  assert.equal(button['aria-expanded'], 'false');
  assert.equal(focused, 'delete');
  click(button);
  let prevented = false;
  const target = { closest: (selector) => (selector === 'li' ? row : form) };
  listeners.keydown[0]({
    key: 'Escape',
    target,
    preventDefault() {
      prevented = true;
    },
  });
  assert.equal(prevented, true);
  assert.equal(form.hidden, true);
  assert.equal(focused, 'delete');
});

test('deletion focuses the success notice after the saved profiles refresh', () => {
  const { listeners } = loadScript('ui.js');
  let focused = false;
  const notice = {
    focus() {
      focused = true;
    },
  };
  const target = {
    id: 'saved-profiles',
    querySelectorAll: () => [],
    querySelector: (selector) =>
      selector === '[data-profile-deleted]' ? notice : null,
  };
  listeners['htmx:afterSwap'][0]({ target });
  assert.equal(focused, true);
});

test('section nav observes the combined card and stays active through its route column', () => {
  const context = loadScript('ui.js');
  const ids = ['next-session', 'skill-graph', 'skill-gap', 'learning-path'];
  const sections = ids.map((id, index) => ({
    id,
    top: index * 1000,
    getBoundingClientRect() {
      return { top: this.top };
    },
  }));
  const links = ids.map((id) => ({
    current: null,
    getAttribute: () => `#${id}`,
    setAttribute(name, value) {
      this.current = value;
    },
    removeAttribute() {
      this.current = null;
    },
    getBoundingClientRect: () => ({ left: 0, right: 70 }),
  }));
  const nav = {
    querySelectorAll: () => links,
    getBoundingClientRect: () => ({ bottom: 60, left: 0, right: 360 }),
  };
  context.document.querySelector = (selector) =>
    selector === '.section-nav'
      ? nav
      : sections.find((section) => `#${section.id}` === selector);
  let update;
  const observed = [];
  context.IntersectionObserver = context.window.IntersectionObserver = class {
    constructor(callback) {
      update = callback;
    }
    observe(section) {
      observed.push(section);
    }
  };
  context.window.innerHeight = 800;
  context.mountSectionNav();
  assert.deepEqual(observed, sections);
  const active = () => links.filter((link) => link.current === 'location');
  assert.deepEqual(active(), [links[0]]);

  // The card header is above the viewport while its stacked route column is visible.
  sections[0].top = -600;
  sections[1].top = 400;
  update([{ target: sections[0], isIntersecting: true }]);
  assert.deepEqual(active(), [links[0]]);
  sections[1].top = 80;
  update([
    { target: sections[0], isIntersecting: false },
    { target: sections[1], isIntersecting: true },
  ]);
  assert.deepEqual(active(), [links[1]]);
});

test('new tutor replies retire older proposals, cap the thread and scroll to the latest message', () => {
  const { document, listeners } = loadScript('ui.js');
  document.createElement = () => ({});
  const children = Array.from({ length: 52 }, (_, index) => ({
    tutor: index % 2 === 1,
    proposal: {
      removed: false,
      remove() {
        this.removed = true;
      },
    },
    querySelector() {
      return this.proposal;
    },
    adjustment: {
      textContent: 'Add Docker',
      replaceWith(text) {
        this.replacement = text;
      },
    },
    querySelectorAll() {
      return [this.adjustment];
    },
    remove() {
      children.splice(children.indexOf(this), 1);
    },
  }));
  const replies = children.filter((child) => child.tutor);
  const target = {
    id: 'tutor-reply',
    children,
    get firstElementChild() {
      return children[0];
    },
    querySelector: () => null,
    querySelectorAll: (selector) =>
      selector === '.tutor-bubble' ? replies : [],
    scrollHeight: 1000,
  };
  listeners['htmx:afterSwap'][0]({ target });
  assert.equal(children.length, 50);
  assert.ok(replies.slice(0, -1).every((reply) => reply.proposal.removed));
  assert.equal(replies.at(-1).proposal.removed, false);
  assert.ok(
    replies
      .slice(0, -1)
      .every(
        (reply) => reply.adjustment.replacement.textContent === 'Add Docker',
      ),
  );
  assert.equal(replies.at(-1).adjustment.replacement, undefined);
  assert.equal(target.scrollTop, target.scrollHeight);
});

test('opening the persisted tutor conversation shows its most recent messages', () => {
  const { document, listeners } = loadScript('ui.js');
  const thread = { scrollHeight: 1200 };
  const dialog = {
    showModal() {
      this.open = true;
    },
    querySelector: () => thread,
  };
  document.getElementById = () => dialog;
  listeners.click[1]({
    target: { closest: (selector) => selector === '[data-open-tutor]' },
  });
  assert.equal(dialog.open, true);
  assert.equal(thread.scrollTop, 1200);
});

test('applying a tutor adjustment keeps the dialog open after the plan swaps', () => {
  const { document, listeners } = loadScript('ui.js', {
    '.request-loading': { hidden: true },
    '.request-error': { hidden: true },
  });
  const thread = { scrollHeight: 1200 };
  const input = {
    focus() {
      this.focused = true;
    },
  };
  const dialog = {
    showModal() {
      this.open = true;
    },
    querySelector: (selector) =>
      selector === '.tutor-thread' ? thread : input,
  };
  document.getElementById = () => dialog;
  const plan = {
    id: 'plan',
    setAttribute() {},
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  const button = {
    matches: (selector) => selector === '[data-path-adjustment]',
    closest: () => ({ open: true }),
  };
  listeners['htmx:beforeRequest'][0]({ detail: { elt: button, target: plan } });
  listeners['htmx:afterSwap'][0]({ target: plan });
  assert.equal(dialog.open, true);
  assert.equal(thread.scrollTop, 1200);
  assert.equal(input.focused, true);
  dialog.open = false;
  listeners['htmx:afterSwap'][0]({ target: plan });
  assert.equal(dialog.open, false);
});

test('chat sends append user text safely and restore failed messages for retry', () => {
  const { document, listeners } = loadScript('ui.js', {
    '.request-loading': { hidden: true },
    '.request-error': { hidden: true },
  });
  const error = { hidden: false };
  const input = { value: '<hello>', focus() {} };
  const form = {
    dataset: {},
    elements: { message: input },
    matches: (selector) => selector === '[data-tutor-chat]',
    closest: () => ({ open: true }),
    querySelector: () => error,
  };
  const bubbles = [];
  const target = {
    append: (bubble) => bubbles.push(bubble),
    setAttribute() {},
    removeAttribute() {},
  };
  document.createElement = () => ({});
  const detail = { elt: form, target, xhr: { status: 500 } };
  listeners['htmx:beforeRequest'][0]({ detail });
  assert.equal(bubbles.length, 1);
  assert.equal(bubbles[0].textContent, '<hello>');
  assert.equal(bubbles[0].className, 'chat-bubble user-bubble');
  assert.equal(input.value, '');
  assert.equal(error.hidden, true);
  listeners['htmx:afterRequest'][0]({ detail });
  assert.equal(input.value, '<hello>');
  assert.equal(error.hidden, false);
  assert.match(error.textContent, /could not be sent/);
  assert.equal(form.dataset.sentMessage, undefined);
  listeners['htmx:beforeRequest'][0]({ detail });
  detail.xhr.status = 200;
  listeners['htmx:afterRequest'][0]({ detail });
  assert.equal(input.value, '');
  assert.equal(error.hidden, true);
});
