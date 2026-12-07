(function () {
  let ws = null;
  let currentState = 'DORMANT';
  let lastHitAreaSent = 0;
  const HIT_AREA_INTERVAL = 2000;

  function init() {
    loadConfig().then(() => {
      connectWebSocket();
      if (window._Live2D) window._Live2D.init();
      if (window._Menu) window._Menu.init();

      requestAnimationFrame(tick);
      window.addEventListener('resize', () => {
      });

      document.addEventListener('mousemove', onMouseMove);
      document.addEventListener('mouseleave', () => {
        if (window.api) window.api.setIgnoreMouse(true);
      });
    });
  }

  async function loadConfig() {
    try {
      const resp = await fetch('../config.json');
      window._CONFIG = await resp.json();
    } catch (e) {
      console.warn('Failed to load config.json:', e);
      window._CONFIG = {
        ws_url: 'ws://127.0.0.1:8765',
        modelPath: 'assets/live2d/',
      };
    }
  }

  function connectWebSocket() {
    const url = window._CONFIG?.ws_url || 'ws://127.0.0.1:8765';
    console.log('Connecting to WS:', url);

    ws = new WebSocket(url);
    ws.onopen = () => {
      console.log('WS connected');
      send({ type: 'ready' });
    };
    ws.onmessage = (e) => {
      try {
        const msg = JSON.parse(e.data);
        handleMessage(msg);
      } catch (err) {
        console.warn('Invalid WS message:', e.data, err);
      }
    };
    ws.onclose = () => {
      console.log('WS disconnected, reconnecting in 2s...');
      setTimeout(connectWebSocket, 2000);
    };
    ws.onerror = (e) => console.warn('WS error:', e);
  }

  function send(msg) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(msg));
    }
  }

  function handleMessage(msg) {
    switch (msg.type) {
      case 'state':
        handleState(msg.value);
        break;
      case 'cursor':
        handleCursor(msg.x, msg.y);
        break;
      case 'menu':
        handleMenu(msg.source, msg.options);
        break;
      case 'click':
        handleClick(msg.x, msg.y);
        break;
      case 'step':
        handleStep(msg.index, msg.total, msg.label);
        break;
      case 'bubble':
        showBubble(msg.text);
        break;
      case 'error':
        showBubble('❌ ' + msg.message);
        break;
    }
  }

  function handleState(value) {
    currentState = value;
    if (window._Live2D) window._Live2D.applyState(value);
    const hideMenuStates = ['DORMANT', 'PLANNING', 'EXECUTING', 'DONE', 'ERROR'];
    if (hideMenuStates.includes(value) && window._Menu) {
      window._Menu.hide();
    }
    const hideBubbleStates = ['DORMANT'];
    if (hideBubbleStates.includes(value)) hideBubble();
  }

  function handleCursor(x, y) {
    if (window._Menu && window._Menu.isVisible()) {
      window._Menu.updateCursor(x, y);
    }
    if (window._Live2D) {
      const rect = document.getElementById('app').getBoundingClientRect();
      window._Live2D.focus(x - rect.left, y - rect.top);
    }
  }

  function handleMenu(source, options) {
    if (window._Menu) window._Menu.show(options, source);
  }

  function handleClick(x, y) {
    if (currentState !== 'MENU') return;
    const result = window._Menu ? window._Menu.handleClickAt(x, y) : null;
    if (result) {
      send({
        type: 'menu_selected',
        optionId: result.optionId,
        label: result.label,
      });
    } else {
      send({ type: 'menu_cancelled' });
    }
  }

  function handleStep(index, total, label) {
    const progress = document.getElementById('progress');
    const bar = document.getElementById('progress-bar');
    const text = document.getElementById('progress-text');
    if (!progress) return;
    progress.classList.remove('hidden');
    if (bar) bar.style.width = Math.round((index / total) * 100) + '%';
    if (text) text.textContent = `步骤 ${index}/${total} · ${label}`;
    if (index >= total) {
      setTimeout(() => progress.classList.add('hidden'), 1200);
    }
  }

  function showBubble(text) {
    const el = document.getElementById('bubble');
    if (!el) return;
    el.textContent = text;
    el.classList.remove('hidden');
    clearTimeout(showBubble._t);
    showBubble._t = setTimeout(() => hideBubble(), 4000);
  }

  function hideBubble() {
    const el = document.getElementById('bubble');
    if (el) el.classList.add('hidden');
  }

  async function sendHitArea() {
    if (!window.api || !window._Live2D) return;
    const bounds = await window.api.getWindowBounds();
    if (!bounds) return;
    const hitLocal = window._Live2D.getHitArea();
    if (!hitLocal) return;
    const rect = {
      x: bounds.x + hitLocal.x,
      y: bounds.y + hitLocal.y,
      w: hitLocal.w,
      h: hitLocal.h,
    };
    send({ type: 'hit_area', rect });
  }

  function tick() {
    const now = Date.now();
    if (now - lastHitAreaSent > HIT_AREA_INTERVAL) {
      sendHitArea();
      lastHitAreaSent = now;
    }
    requestAnimationFrame(tick);
  }

  function onMouseMove(e) {
    const onModel = isInLive2DArea(e.clientX, e.clientY);
    const inMenu = window._Menu && window._Menu.isVisible();
    if (window.api) {
      window.api.setIgnoreMouse(!onModel && !inMenu);
    }
    const html = document.documentElement;
    html.classList.remove('live-interactive', 'menu-interactive');
    if (inMenu) {
      html.classList.add('menu-interactive');
    } else if (onModel) {
      html.classList.add('live-interactive');
    }
  }

  function isInLive2DArea(screenX, screenY) {
    if (!window._Live2D) return false;
    const hit = window._Live2D.getHitArea();
    if (!hit) return false;
    const rect = document.getElementById('app').getBoundingClientRect();
    const localX = screenX - rect.left;
    const localY = screenY - rect.top;
    return localX >= hit.x && localX <= hit.x + hit.w && localY >= hit.y && localY <= hit.y + hit.h;
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();