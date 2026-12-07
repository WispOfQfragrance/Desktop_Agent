(function () {
  let app = null;
  let character = null;
  let state = 'DORMANT';
  let focusTarget = { x: 0.5, y: 0.5 };
  let canvasWidth = 400;
  let canvasHeight = 600;
  let blinkTimer = 0;
  let blinkOpen = true;

  function init() {
    canvasWidth = window.innerWidth;
    canvasHeight = window.innerHeight;

    app = new PIXI.Application({
      width: canvasWidth,
      height: canvasHeight,
      backgroundAlpha: 0,
      transparent: true,
      antialias: true,
    });

    const c = app.view;
    c.id = 'live2d-canvas';
    c.style.position = 'absolute';
    c.style.bottom = '0';
    c.style.left = '50%';
    c.style.transform = 'translateX(-50%)';
    c.style.pointerEvents = 'none';
    document.getElementById('app').appendChild(c);

    window.addEventListener('resize', () => {
      canvasWidth = window.innerWidth;
      canvasHeight = window.innerHeight;
      app.renderer.resize(canvasWidth, canvasHeight);
      if (character && character.updateLayout) character.updateLayout();
    });

    createPlaceholder();
    applyState('DORMANT');
    setupIdleLoop();
  }

  function ellipsePath(g, x, y, rx, ry) {
    const steps = 24;
    for (let i = 0; i <= steps; i++) {
      const a = (i / steps) * Math.PI * 2;
      const px = x + Math.cos(a) * rx;
      const py = y + Math.sin(a) * ry;
      if (i === 0) g.moveTo(px, py); else g.lineTo(px, py);
    }
  }

  function roundedRectPath(g, x, y, w, h, r) {
    g.moveTo(x + r, y);
    g.lineTo(x + w - r, y);
    g.quadraticCurveTo(x + w, y, x + w, y + r);
    g.lineTo(x + w, y + h - r);
    g.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    g.lineTo(x + r, y + h);
    g.quadraticCurveTo(x, y + h, x, y + h - r);
    g.lineTo(x, y + r);
    g.quadraticCurveTo(x, y, x + r, y);
    g.closePath();
  }

  function createPlaceholder() {
    const g = new PIXI.Graphics();
    character = {
      graphics: g,
      x: canvasWidth / 2,
      y: canvasHeight - 120,
      width: 260,
      height: 300,
      updateLayout: () => {
        character.x = canvasWidth / 2;
        character.y = canvasHeight - 120;
      },
      getBounds: () => ({
        x: character.x - character.width / 2,
        y: character.y - character.height,
        w: character.width,
        h: character.height,
      }),
      play: () => {},
      setExpression: () => {},
    };
    app.stage.addChild(g);
    animate();
  }

  function animate() {
    const start = performance.now();
    function step() {
      const now = performance.now();
      const t = (now - start) / 1000;

      blinkTimer += 1;
      if (blinkTimer > 150 && blinkOpen) {
        blinkOpen = false;
        blinkTimer = 0;
      } else if (blinkTimer > 6 && !blinkOpen) {
        blinkOpen = true;
        blinkTimer = 0;
      }

      if (character && character.graphics) {
        character.graphics.clear();
        drawCharacter(character.graphics, t);
      }
      requestAnimationFrame(step);
    }
    step();
  }

  function drawCharacter(g, t) {
    const cx = character.x - canvasWidth / 2;
    const baseY = character.y - canvasHeight;
    const bob = Math.sin(t * 1.5) * 4;
    const tailSwing = Math.sin(t * 3) * 12;
    const eyeOffsetX = (focusTarget.x - 0.5) * 6;
    const eyeOffsetY = (focusTarget.y - 0.5) * 4;

    g.lineStyle(2, 0x1a3a5c, 1);
    g.beginFill(0xffffff, 0.55);
    ellipsePath(g, cx, baseY + 120, 90, 18);
    g.endFill();

    g.lineStyle(3, 0x1a3a5c, 1);
    g.beginFill(0x1e90ff, 1);
    g.moveTo(cx + 50, baseY - 10 + bob);
    g.quadraticCurveTo(cx + 100 + tailSwing, baseY - 30 + bob, cx + 120 + tailSwing, baseY - 60 + bob);
    g.quadraticCurveTo(cx + 95 + tailSwing * 0.8, baseY - 20 + bob, cx + 55, baseY + 10 + bob);
    g.closePath();
    g.endFill();

    g.beginFill(0x1e90ff, 1);
    ellipsePath(g, cx - 30, baseY - 80 + bob * 0.6, 20, 35);
    g.endFill();
    g.beginFill(0x1e90ff, 1);
    ellipsePath(g, cx + 30, baseY - 80 + bob * 0.6, 20, 35);
    g.endFill();

    g.lineStyle(3, 0x1a3a5c, 1);
    g.beginFill(0x2980b9, 1);
    ellipsePath(g, cx, baseY - 30 + bob, 10, 40);
    g.endFill();

    g.lineStyle(0, 0, 0);
    g.beginFill(0x1a3a5c, 1);
    g.moveTo(cx - 55, baseY + 50 + bob);
    g.quadraticCurveTo(cx - 85, baseY + 85 + bob, cx - 30, baseY + 75 + bob);
    g.quadraticCurveTo(cx - 20, baseY + 62 + bob, cx - 45, baseY + 55 + bob);
    g.closePath();
    g.endFill();

    g.beginFill(0x1e90ff, 1);
    ellipsePath(g, cx, baseY + 40 + bob * 0.6, 85, 65);
    g.endFill();

    g.lineStyle(2, 0x1a3a5c, 1);
    g.beginFill(0x3498db, 1);
    ellipsePath(g, cx - 35, baseY + 25 + bob, 22, 18);
    g.endFill();
    g.beginFill(0x3498db, 1);
    ellipsePath(g, cx + 35, baseY + 25 + bob, 22, 18);
    g.endFill();

    g.lineStyle(0, 0, 0);

    g.beginFill(0xffffff, 1);
    if (blinkOpen) {
      ellipsePath(g, cx - 30 + eyeOffsetX, baseY + 50 + bob + eyeOffsetY, 15, 13);
      g.endFill();
      g.beginFill(0xffffff, 1);
      ellipsePath(g, cx + 30 + eyeOffsetX, baseY + 50 + bob + eyeOffsetY, 15, 13);
      g.endFill();

      g.beginFill(0x1a1a2e, 1);
      ellipsePath(g, cx - 28 + eyeOffsetX * 1.5, baseY + 51 + bob + eyeOffsetY * 1.5, 7, 9);
      g.endFill();
      g.beginFill(0x1a1a2e, 1);
      ellipsePath(g, cx + 32 + eyeOffsetX * 1.5, baseY + 51 + bob + eyeOffsetY * 1.5, 7, 9);
      g.endFill();

      g.beginFill(0xffffff, 1);
      ellipsePath(g, cx - 25 + eyeOffsetX * 1.5, baseY + 47 + bob + eyeOffsetY * 1.5, 2.5, 3);
      g.endFill();
      g.beginFill(0xffffff, 1);
      ellipsePath(g, cx + 35 + eyeOffsetX * 1.5, baseY + 47 + bob + eyeOffsetY * 1.5, 2.5, 3);
      g.endFill();
    } else {
      g.lineStyle(3, 0x1a3a5c, 1);
      g.moveTo(cx - 45 + eyeOffsetX, baseY + 48 + bob);
      g.lineTo(cx - 15 + eyeOffsetX, baseY + 48 + bob);
      g.moveTo(cx + 15 + eyeOffsetX, baseY + 48 + bob);
      g.lineTo(cx + 45 + eyeOffsetX, baseY + 48 + bob);
      g.lineStyle(0, 0, 0);
    }

    g.beginFill(0xffc0cb, 0.5);
    ellipsePath(g, cx - 52, baseY + 58 + bob, 10, 6);
    g.endFill();
    g.beginFill(0xffc0cb, 0.5);
    ellipsePath(g, cx + 52, baseY + 58 + bob, 10, 6);
    g.endFill();

    g.lineStyle(2.5, 0x1a3a5c, 1);
    g.beginFill(0xff6b6b, 1);
    const mouthY = baseY + 82 + bob;
    if (state === 'DONE' || state === 'HAPPY') {
      g.moveTo(cx - 14, mouthY);
      g.quadraticCurveTo(cx, mouthY + 16, cx + 14, mouthY);
      g.quadraticCurveTo(cx, mouthY + 8, cx - 14, mouthY);
      g.closePath();
    } else if (state === 'ERROR') {
      g.moveTo(cx - 12, mouthY + 6);
      g.quadraticCurveTo(cx, mouthY - 4, cx + 12, mouthY + 6);
    } else if (state === 'PLANNING' || state === 'THINKING') {
      g.moveTo(cx - 6, mouthY);
      g.lineTo(cx + 4, mouthY - 3);
      g.lineTo(cx + 10, mouthY + 2);
    } else if (state === 'WAKING' || state === 'MENU') {
      ellipsePath(g, cx, mouthY + 5, 8, 9);
    } else {
      g.moveTo(cx - 10, mouthY);
      g.quadraticCurveTo(cx, mouthY + 5, cx + 10, mouthY);
      g.quadraticCurveTo(cx, mouthY + 2, cx - 10, mouthY);
      g.closePath();
    }
    g.endFill();

    g.lineStyle(0, 0, 0);
    g.beginFill(0xffffff, 0.7);
    ellipsePath(g, cx - 25, baseY - 10 + bob, 8, 4);
    g.endFill();
    g.beginFill(0xffffff, 0.7);
    ellipsePath(g, cx + 20, baseY - 15 + bob, 6, 3.5);
    g.endFill();
    g.beginFill(0xffffff, 0.7);
    ellipsePath(g, cx - 35, baseY + 5 + bob, 5, 2.5);
    g.endFill();
  }

  function applyState(newState) {
    state = newState;
    if (character) character.updateLayout();
  }

  function setupIdleLoop() {
    setInterval(() => {
      if (state === 'DORMANT') {
        const now = Date.now();
        if (now - lastIdleAction > 12000 + Math.random() * 8000) {
          lastIdleAction = now;
          focusTarget.x = 0.3 + Math.random() * 0.4;
          focusTarget.y = 0.3 + Math.random() * 0.3;
        }
      }
    }, 1000);
  }

  function focus(x, y) {
    focusTarget.x = Math.max(0, Math.min(1, x / canvasWidth));
    focusTarget.y = Math.max(0, Math.min(1, y / canvasHeight));
  }

  function getHitArea() {
    if (!character) return null;
    return character.getBounds();
  }

  window._Live2D = {
    init,
    applyState,
    getHitArea,
    focus,
    getState: () => state,
  };
})();