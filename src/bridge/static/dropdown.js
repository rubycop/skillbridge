let dropdownCount = 0;

function enhanceSuggestions(root) {
  for (const input of root.querySelectorAll('input[list]')) {
    if (!input.list) continue;
    const choices = Array.from(input.list.options, (option) => option.value);
    const wrapper = document.createElement('span');
    const menu = document.createElement('span');
    const wasFocused = document.activeElement === input;
    let active = -1;

    wrapper.className = 'dropdown';
    menu.className = 'dropdown-menu';
    menu.id = `suggestions-${++dropdownCount}`;
    menu.setAttribute('role', 'listbox');
    menu.setAttribute('aria-label', 'Suggestions');
    menu.hidden = true;
    input.before(wrapper);
    wrapper.append(input, menu);
    input.removeAttribute('list');
    input.setAttribute('autocomplete', 'off');
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-controls', menu.id);
    input.setAttribute('aria-expanded', 'false');

    function close() {
      menu.hidden = true;
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
      active = -1;
    }

    function show() {
      close();
      const query = input.value.trim().toLowerCase();
      const source = input.dataset.suggestions;
      const available =
        source === undefined
          ? choices
          : Array.from(
              document.getElementById(source).options,
              (option) => option.value,
            );
      const matches = available.filter((choice) =>
        choice.toLowerCase().includes(query),
      );
      menu.replaceChildren(
        ...matches.map((choice, index) => {
          const option = document.createElement('span');
          option.className = 'dropdown-option';
          option.id = `${menu.id}-${index}`;
          option.setAttribute('role', 'option');
          option.setAttribute('aria-selected', 'false');
          option.textContent = choice;
          return option;
        }),
      );
      if (!matches.length) return;

      menu.hidden = false;
      const { top, bottom } = input.getBoundingClientRect();
      const viewport = window.visualViewport;
      const above = top - (viewport?.offsetTop ?? 0);
      const below =
        (viewport ? viewport.offsetTop + viewport.height : window.innerHeight) -
        bottom;
      wrapper.classList.toggle(
        'opens-up',
        below < menu.offsetHeight && above > below,
      );
      input.setAttribute('aria-expanded', 'true');
    }

    function choose(option) {
      input.value = option.textContent;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      close();
    }

    input.addEventListener('focus', show);
    input.addEventListener('input', show);
    input.addEventListener('click', () => {
      if (menu.hidden) show();
    });
    input.addEventListener('blur', close);
    input.addEventListener('change', close);
    menu.addEventListener('mousedown', (event) => {
      if (event.target.closest('.dropdown-option')) event.preventDefault();
    });
    menu.addEventListener('click', (event) => {
      const option = event.target.closest('.dropdown-option');
      if (option) choose(option);
    });

    input.addEventListener('keydown', (event) => {
      if (event.isComposing) return;
      const { key } = event;
      if (key === 'ArrowDown' || key === 'ArrowUp') {
        if (menu.hidden) show();
        if (menu.hidden) return;

        event.preventDefault();
        const options = menu.children;
        const last = options.length - 1;
        options[active]?.setAttribute('aria-selected', 'false');
        if (key === 'ArrowDown') {
          active = Math.min(active + 1, last);
        } else {
          active = active < 0 ? last : Math.max(active - 1, 0);
        }
        const option = options[active];
        option.setAttribute('aria-selected', 'true');
        input.setAttribute('aria-activedescendant', option.id);
        option.scrollIntoView({ block: 'nearest' });
      } else if (key === 'Enter' && active >= 0) {
        event.preventDefault();
        choose(menu.children[active]);
      } else if (key === 'Escape' && !menu.hidden) {
        event.preventDefault();
        close();
      }
    });

    if (wasFocused) input.focus({ preventScroll: true });
  }
}

enhanceSuggestions(document);
document.body.addEventListener('htmx:afterSwap', (event) =>
  enhanceSuggestions(event.target),
);
