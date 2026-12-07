(function () {
  let menuContainer = null;
  let menuOptions = [];
  let centerX = 0;
  let centerY = 0;
  let radius = 120;
  let currentSource = '';
  let cursorInWindow = { x: 0, y: 0 };

  function init() {
    menuContainer = document.getElementById('menu-container');
    radius = window._CONFIG?.menu?.radius || 120;
  }

  function show(options, source) {
    hide();
    currentSource = source;
    menuOptions = options || [];

    const appRect = document.getElementById('app').getBoundingClientRect();
    centerX = appRect.width / 2;
    centerY = appRect.height * 0.55;

    const total = menuOptions.length;
    menuOptions.forEach((opt, i) => {
      const angle = Math.PI * (0.15 + 0.7 * i / Math.max(total - 1, 1));
      const x = centerX + Math.cos(angle) * radius;
      const y = centerY - Math.sin(angle) * radius * 0.65;

      const el = document.createElement('div');
      el.className = 'option';
      el.textContent = opt.label;
      el.dataset.optionId = opt.id;
      el.dataset.label = opt.label;
      el.style.left = x + 'px';
      el.style.top = y + 'px';

      menuContainer.appendChild(el);
    });
  }

  function hide() {
    if (menuContainer) menuContainer.innerHTML = '';
    menuOptions = [];
    currentSource = '';
  }

  function updateCursor(x, y) {
    cursorInWindow.x = x;
    cursorInWindow.y = y;

    const rect = document.getElementById('app').getBoundingClientRect();
    const relX = x - rect.left;
    const relY = y - rect.top;

    const opts = menuContainer?.querySelectorAll('.option') || [];
    opts.forEach((el) => {
      const r = el.getBoundingClientRect();
      const inX = relX >= r.left - rect.left && relX <= r.right - rect.left;
      const inY = relY >= r.top - rect.top && relY <= r.bottom - rect.top;
      if (inX && inY) {
        el.classList.add('highlight');
      } else {
        el.classList.remove('highlight');
      }
    });
  }

  function handleClickAt(x, y) {
    const rect = document.getElementById('app').getBoundingClientRect();
    const relX = x - rect.left;
    const relY = y - rect.top;

    const opts = menuContainer?.querySelectorAll('.option') || [];
    for (const el of opts) {
      const r = el.getBoundingClientRect();
      const inX = relX >= r.left - rect.left && relX <= r.right - rect.left;
      const inY = relY >= r.top - rect.top && relY <= r.bottom - rect.top;
      if (inX && inY) {
        return { optionId: el.dataset.optionId, label: el.dataset.label };
      }
    }
    return null;
  }

  window._Menu = {
    init,
    show,
    hide,
    updateCursor,
    handleClickAt,
    isVisible: () => menuOptions.length > 0,
  };
})();