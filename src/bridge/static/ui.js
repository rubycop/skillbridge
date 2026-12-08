function mountLevels(root) {
  for (const group of root.querySelectorAll('.levels')) {
    if (group.dataset.mounted) continue;
    group.dataset.mounted = 'true';
    const row = group.closest('.skill-row');
    const level = row.querySelector('[name="level"]');
    const radios = [...group.querySelectorAll('input[type="radio"]')];
    group.addEventListener('change', () => {
      level.value = radios.find((radio) => radio.checked).value;
    });
    group.addEventListener('keydown', (event) => {
      if (!['Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const radio = event.key === 'Home' ? radios[0] : radios.at(-1);
      radio.checked = true;
      radio.focus();
      radio.dispatchEvent(new Event('change', { bubbles: true }));
    });
    const remove = row.querySelector('[data-remove-skill]');
    remove.hidden = false;
    remove.addEventListener('click', () => {
      const next = row.nextElementSibling ?? row.previousElementSibling;
      const focus =
        next?.querySelector('[name="skill"]') ??
        row.closest('fieldset').querySelector('[hx-get="/skill-row"]');
      row.remove();
      focus.focus();
    });
  }
}

function validateProfileInput(input) {
  const kind =
    input.name === 'skill'
      ? 'stack'
      : input.form.querySelector('[name="goal_kind"]:checked').value;
  const value = input.value.trim();
  const options =
    kind === 'project'
      ? []
      : document.getElementById(kind === 'role' ? 'role-names' : 'skill-names')
          .options;
  const known = Array.from(options).find(
    (option) => option.value.toLowerCase() === value.toLowerCase(),
  );
  // Server role lookup uses canonical names.
  if (known && kind === 'role') input.value = known.value;
  const message =
    value && kind !== 'project' && !known
      ? kind === 'role'
        ? `${value} is not a known role. Pick a role from the list.`
        : `${value} is not in the skill graph. Pick a skill from the list.`
      : '';
  input.setCustomValidity(message);
  input.setAttribute('aria-invalid', String(Boolean(message)));
  const error = document.getElementById(input.getAttribute('aria-describedby'));
  error.textContent = message;
  error.hidden = !message;
}

function mountProfiles(root) {
  const editor = root.querySelector('#profile-editor');
  const editButton = root.querySelector('button[data-edit-profile]');
  if (editor && editButton) {
    editor.querySelector('summary').hidden = true;
    editButton.hidden = false;
    editor.addEventListener('toggle', () =>
      editButton.setAttribute('aria-expanded', String(editor.open)),
    );
  }
  for (const form of root.querySelectorAll('.profile-form')) {
    if (form.dataset.mounted) continue;
    form.dataset.mounted = 'true';
    const panels = [...form.querySelectorAll('[data-profile-step]')];
    const actions = form.querySelector('[data-step-submit]');
    const goal = form.querySelector('[name="goal_value"]');
    const kinds = [...form.querySelectorAll('[name="goal_kind"]')];
    let current = 0;

    function showStep(step, focus = true) {
      current = step;
      panels.forEach((panel, index) => {
        panel.hidden = index !== step;
      });
      actions.hidden = step !== panels.length - 1;
      if (focus) panels[step].querySelector('h2').focus();
    }

    function move(step) {
      if (step > current) {
        for (const input of panels[current].querySelectorAll(
          '[name="skill"], [name="goal_value"]',
        ))
          validateProfileInput(input);
        const invalid = [
          ...panels[current].querySelectorAll('input, select'),
        ].find((input) => !input.checkValidity());
        if (invalid) {
          invalid.reportValidity();
          return;
        }
      }
      showStep(step);
    }

    function updateRoles() {
      const kind = kinds.find((input) => input.checked).value;
      const isRole = kind === 'role';
      goal.dataset.suggestions = {
        role: 'role-names',
        stack: 'skill-names',
        project: 'goal-options',
      }[kind];
      goal.placeholder = {
        role: 'Search roles',
        stack: 'Search skills',
        project: 'Describe what you want to build',
      }[kind];
      form.querySelector('[data-goal-label]').textContent = isRole
        ? 'Choose desired role'
        : 'What do you want to learn or build?';
      form.querySelector('[data-role-choices]').hidden = !isRole;
      for (const button of form.querySelectorAll('[data-role]')) {
        button.setAttribute(
          'aria-pressed',
          String(
            isRole &&
              goal.value.trim().toLowerCase() ===
                button.dataset.role.toLowerCase(),
          ),
        );
      }
      for (const list of form.querySelectorAll('[data-role-skills]')) {
        list.hidden =
          !isRole ||
          goal.value.trim().toLowerCase() !==
            list.dataset.roleSkills.toLowerCase();
      }
    }

    for (const element of form.querySelectorAll('.wizard-only'))
      element.hidden = false;
    for (const button of form.querySelectorAll('[data-step]')) {
      button.addEventListener('click', () => move(Number(button.dataset.step)));
    }
    for (const button of form.querySelectorAll('[data-role]')) {
      button.addEventListener('click', () => {
        goal.value = button.dataset.role;
        kinds.find((input) => input.value === 'role').checked = true;
        updateRoles();
        goal.dispatchEvent(new Event('change', { bubbles: true }));
      });
    }
    kinds.forEach((input) =>
      input.addEventListener('change', () => {
        updateRoles();
        validateProfileInput(goal);
        goal.dispatchEvent(new Event('change', { bubbles: true }));
      }),
    );
    goal.addEventListener('input', updateRoles);
    updateRoles();
    function validateField(event) {
      if (['skill', 'goal_value'].includes(event.target.name))
        validateProfileInput(event.target);
    }
    form.addEventListener('change', validateField);
    form.addEventListener('blur', validateField, true);
    form.addEventListener('input', (event) => {
      if (event.target.getAttribute('aria-invalid') === 'true')
        validateField(event);
    });
    form.addEventListener(
      'submit',
      (event) => {
        for (const input of form.querySelectorAll(
          '[name="skill"], [name="goal_value"]',
        ))
          validateProfileInput(input);
        const invalid = [...form.querySelectorAll('input, select')].find(
          (input) => !input.checkValidity(),
        );
        if (invalid) {
          event.preventDefault();
          event.stopImmediatePropagation();
          invalid.reportValidity();
        }
      },
      true,
    );
    form.addEventListener(
      'invalid',
      (event) => {
        const panel = event.target.closest('[data-profile-step]');
        if (panel) showStep(Number(panel.dataset.profileStep), false);
      },
      true,
    );
    form.addEventListener('keydown', (event) => {
      if (
        event.key === 'Enter' &&
        !event.defaultPrevented &&
        !event.isComposing &&
        current < panels.length - 1 &&
        event.target.tagName === 'INPUT' &&
        event.target.getAttribute('aria-expanded') !== 'true'
      ) {
        event.preventDefault();
        move(current + 1);
      }
    });
    showStep(0, false);
  }
}

mountProfiles(document);
mountLevels(document);
mountRoute(document);
mountPathViews(document);
let reopenTutor = false;
let focusBeforeSwap = null;
document.body.addEventListener('htmx:beforeSwap', (event) => {
  const active = document.activeElement;
  focusBeforeSwap =
    event.detail.target.id === 'plan' && event.detail.target.contains(active)
      ? {
          section: active.closest('[id]')?.id,
          text: active.textContent.trim(),
        }
      : null;
});
// Put focus back on the same control in the new #plan, so it never jumps to another section.
function restoreFocus() {
  const section =
    focusBeforeSwap && document.getElementById(focusBeforeSwap.section);
  const match = [...(section?.querySelectorAll('button, a[href]') ?? [])].find(
    (control) => control.textContent.trim() === focusBeforeSwap.text,
  );
  match?.focus({ preventScroll: true });
  focusBeforeSwap = null;
}
document.body.addEventListener('htmx:afterSwap', (event) => {
  mountProfiles(event.target);
  mountLevels(event.target);
  if (event.target.id === 'plan') {
    mountSectionNav();
    mountRoute(event.target);
    mountPathViews(event.target);
    if (!reopenTutor) restoreFocus();
    if (reopenTutor) {
      const dialog = document.getElementById('tutor-chat');
      dialog.showModal();
      const thread = dialog.querySelector('.tutor-thread');
      thread.scrollTop = thread.scrollHeight;
      dialog.querySelector('textarea').focus();
      reopenTutor = false;
    }
  }
  if (event.target.id.startsWith('note-')) {
    event.target.hidden = false;
    document
      .querySelector(`[data-explain][aria-controls="${event.target.id}"]`)
      .setAttribute('aria-expanded', 'true');
  }
  if (event.target.id === 'tutor-reply') {
    const replies = event.target.querySelectorAll('.tutor-bubble');
    Array.from(replies)
      .slice(0, -1)
      .forEach((reply) => {
        reply.querySelector('[data-order-proposal]')?.remove();
        reply.querySelectorAll('[data-path-adjustment]').forEach((button) => {
          const text = document.createElement('span');
          text.className = 'path-adjustment-label';
          text.textContent = button.textContent;
          button.replaceWith(text);
        });
      });
    while (event.target.children.length > 50)
      event.target.firstElementChild.remove();
    event.target.scrollTop = event.target.scrollHeight;
  }
  if (event.target.id === 'saved-profiles')
    event.target.querySelector('[data-profile-deleted]')?.focus();
});

function setDeleteConfirmation(row, open) {
  const button = row.querySelector('[data-delete-profile]');
  const form = row.querySelector('.delete-profile-form');
  form.hidden = !open;
  row.querySelector('.saved-profile-row').hidden = open;
  button.setAttribute('aria-expanded', String(open));
  (open ? form.querySelector('[data-cancel-delete]') : button).focus();
}

document.addEventListener('click', (event) => {
  const button = event.target.closest(
    '[data-delete-profile], [data-cancel-delete]',
  );
  if (button)
    setDeleteConfirmation(
      button.closest('li'),
      button.hasAttribute('data-delete-profile'),
    );
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape')
    document
      .querySelector('.metric-help:is(:hover, :focus-within)')
      ?.setAttribute('data-tooltip-dismissed', '');
  if (event.key === 'Escape' && event.target.closest('.delete-profile-form')) {
    event.preventDefault();
    setDeleteConfirmation(event.target.closest('li'), false);
  }
});

function mountRoute(root) {
  const route = root.querySelector('.route-scroll');
  const current =
    route?.querySelector('.route-choice[aria-current="true"]') ??
    route?.querySelector('.path-item.next');
  if (current)
    route.scrollTop =
      current.getBoundingClientRect().top - route.getBoundingClientRect().top;
}

function mountPathViews(root) {
  const path = root.querySelector('#learning-path');
  if (!path || path.dataset.mounted) return;
  path.dataset.mounted = 'true';
  const controls = path.querySelector('[data-path-switch]');
  const buttons = [...controls.querySelectorAll('[data-path-view]')];
  const list = path.querySelector('#path-list');
  const calendar = path.querySelector('#path-calendar');
  const months = [...calendar.querySelectorAll('[data-calendar-month]')];
  let current = Number(calendar.dataset.startMonth);

  function showView(view) {
    list.hidden = view === 'calendar';
    calendar.hidden = view !== 'calendar';
    for (const button of buttons)
      button.setAttribute(
        'aria-pressed',
        String(button.dataset.pathView === view),
      );
  }

  let view = 'list';
  try {
    if (window.localStorage.getItem('learning-path-view') === 'calendar')
      view = 'calendar';
  } catch {
    // Storage can be unavailable in private browsing.
  }
  showView(view);
  controls.hidden = false;
  for (const button of buttons) {
    button.addEventListener('click', () => {
      showView(button.dataset.pathView);
      try {
        window.localStorage.setItem(
          'learning-path-view',
          button.dataset.pathView,
        );
      } catch {
        // The switch still works without persistence.
      }
    });
  }
  for (const button of calendar.querySelectorAll('[data-calendar-step]')) {
    button.addEventListener('click', () => {
      const step = Number(button.dataset.calendarStep);
      const next = current + step;
      if (next < 0 || next >= months.length) return;
      months[current].hidden = true;
      months[next].hidden = false;
      current = next;
      months[current]
        .querySelector('[data-calendar-step]:not(:disabled)')
        .focus();
    });
  }
}

let sectionObserver;
function mountSectionNav() {
  sectionObserver?.disconnect();
  const nav = document.querySelector('.section-nav');
  if (!nav || !('IntersectionObserver' in window)) return;
  const links = [...nav.querySelectorAll('a')];
  const sections = links.map((link) =>
    document.querySelector(link.getAttribute('href')),
  );
  const visible = new Set();
  function update(entries) {
    for (const entry of entries) {
      if (entry.isIntersecting) visible.add(entry.target);
      else visible.delete(entry.target);
    }
    const marker = nav.getBoundingClientRect().bottom + 24;
    let current = 0;
    sections.forEach((section, index) => {
      if (section.getBoundingClientRect().top <= marker) current = index;
    });
    const firstVisible = sections.findIndex((section) => visible.has(section));
    if (firstVisible !== -1) current = firstVisible;
    links.forEach((link, index) => {
      if (index === current) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    });
    const active = links[current];
    const bounds = nav.getBoundingClientRect();
    const rect = active.getBoundingClientRect();
    if (rect.left < bounds.left || rect.right > bounds.right) {
      nav.scrollLeft +=
        rect.left - bounds.left - (nav.clientWidth - rect.width) / 2;
    }
  }
  sectionObserver = new IntersectionObserver(update, {
    rootMargin: `-76px 0px -${Math.round(window.innerHeight * 0.6)}px 0px`,
  });
  sections.forEach((section) => sectionObserver.observe(section));
  update([]);
}
mountSectionNav();
window.addEventListener('resize', mountSectionNav);

document.addEventListener('click', (event) => {
  const edit = event.target.closest('[data-edit-profile]');
  if (edit) {
    const editor = document.getElementById('profile-editor');
    editor.open = edit.tagName === 'BUTTON' ? !editor.open : true;
  }
  if (event.target.closest('[data-open-tutor]')) {
    const dialog = document.getElementById('tutor-chat');
    dialog.showModal();
    const thread = dialog.querySelector('.tutor-thread');
    thread.scrollTop = thread.scrollHeight;
  }
  if (event.target.closest('[data-close-tutor]'))
    document.getElementById('tutor-chat').close();
  if (event.target.closest('[data-reload]')) window.location.reload();
  const more = event.target.closest('[data-calendar-more]');
  if (more) {
    const expanded = more.getAttribute('aria-expanded') !== 'true';
    for (const chip of more
      .closest('.calendar-day')
      .querySelectorAll('[data-calendar-extra]'))
      chip.hidden = !expanded;
    more.setAttribute('aria-expanded', String(expanded));
    more.textContent = expanded
      ? 'Show fewer'
      : `+${more.dataset.calendarMore} more`;
  }
  const keep = event.target.closest('[data-keep-order]');
  if (keep) {
    const answer = keep.closest('.tutor-answer');
    answer.querySelector('.tutor-controls').hidden = true;
    const status = answer.querySelector('[data-order-status]');
    status.textContent = 'Current order kept. Your path did not change.';
    status.hidden = false;
  }
});

for (const name of ['pointerover', 'focusin']) {
  document.addEventListener(name, (event) => {
    event.target
      .closest('.metric-help')
      ?.removeAttribute('data-tooltip-dismissed');
  });
}

// Stop HTMX's delegated click handler once a note is loaded.
document.addEventListener(
  'click',
  (event) => {
    const button = event.target.closest('[data-explain]');
    if (!button) return;
    const note = document.getElementById(button.getAttribute('aria-controls'));
    if (!note.querySelector('[data-note-loaded]')) return;
    event.preventDefault();
    event.stopPropagation();
    note.hidden = !note.hidden;
    button.setAttribute('aria-expanded', String(!note.hidden));
  },
  true,
);

const loading = document.querySelector('.request-loading');
const requestError = document.querySelector('.request-error');
let requests = 0;
let loadingTimer;
document.body.addEventListener('htmx:beforeRequest', (event) => {
  const local =
    event.detail.elt.matches('[data-explain]') ||
    event.detail.elt.closest('.tutor-dialog');
  if (!local) {
    requests += 1;
    // Only slow requests get the loading card; fast ones would just flash it.
    clearTimeout(loadingTimer);
    loadingTimer = setTimeout(() => (loading.hidden = requests === 0), 400);
  }
  requestError.hidden = true;
  event.detail.target.setAttribute('aria-busy', 'true');
  const form = event.detail.elt;
  if (form.matches('[data-path-adjustment]'))
    reopenTutor = Boolean(form.closest('dialog')?.open);
  if (form.matches('[data-tutor-chat]')) {
    const input = form.elements.message;
    const bubble = document.createElement('p');
    bubble.className = 'chat-bubble user-bubble';
    bubble.textContent = input.value;
    form.dataset.sentMessage = input.value;
    event.detail.target.append(bubble);
    event.detail.target.scrollTop = event.detail.target.scrollHeight;
    input.value = '';
    form.querySelector('[data-chat-error]').hidden = true;
  }
});

document.body.addEventListener('htmx:afterRequest', (event) => {
  const local =
    event.detail.elt.matches('[data-explain]') ||
    event.detail.elt.closest('.tutor-dialog');
  if (!local) requests = Math.max(0, requests - 1);
  if (requests === 0) {
    clearTimeout(loadingTimer);
    loading.hidden = true;
  }
  event.detail.target.removeAttribute('aria-busy');
  const form = event.detail.elt;
  if (form.matches('[data-tutor-chat]')) {
    if (event.detail.xhr.status < 200 || event.detail.xhr.status >= 300) {
      const error = form.querySelector('[data-chat-error]');
      error.textContent = 'The message could not be sent. Try again.';
      error.hidden = false;
      if (!form.elements.message.value)
        form.elements.message.value = form.dataset.sentMessage;
    }
    delete form.dataset.sentMessage;
    if (form.closest('dialog').open) form.elements.message.focus();
  }
});
for (const name of [
  'htmx:responseError',
  'htmx:sendError',
  'htmx:timeout',
  'htmx:swapError',
]) {
  document.body.addEventListener(name, (event) => {
    if (event.detail.elt.closest('.tutor-dialog')) {
      const error = document.createElement('p');
      error.className = 'notice error';
      error.setAttribute('role', 'alert');
      error.textContent = 'The reply could not be loaded. Try again.';
      event.detail.target.append(error);
    } else requestError.hidden = false;
  });
}
