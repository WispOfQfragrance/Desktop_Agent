const { app, BrowserWindow, ipcMain, screen } = require('electron');
const path = require('path');
const fs = require('fs');

let mainWindow = null;

function loadConfig() {
  try {
    const cfgPath = path.join(__dirname, 'config.json');
    return JSON.parse(fs.readFileSync(cfgPath, 'utf-8'));
  } catch (e) {
    console.error('Failed to load config:', e);
    return {};
  }
}

function getDefaultPosition(cfg) {
  const primary = screen.getPrimaryDisplay();
  const { workArea } = primary;
  const w = cfg.window?.width || 400;
  const h = cfg.window?.height || 600;
  const pos = cfg.window?.position || 'bottom-right';

  switch (pos) {
    case 'top-left':
      return { x: workArea.x + 40, y: workArea.y + 40 };
    case 'top-right':
      return { x: workArea.x + workArea.width - w - 40, y: workArea.y + 40 };
    case 'bottom-left':
      return { x: workArea.x + 40, y: workArea.y + workArea.height - h - 40 };
    case 'bottom-right':
    default:
      return { x: workArea.x + workArea.width - w - 40, y: workArea.y + workArea.height - h - 40 };
  }
}

function createWindow() {
  const cfg = loadConfig();
  const pos = getDefaultPosition(cfg);

  mainWindow = new BrowserWindow({
    width: cfg.window?.width || 400,
    height: cfg.window?.height || 600,
    x: pos.x,
    y: pos.y,
    transparent: true,
    frame: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    hasShadow: false,
    resizable: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.setAlwaysOnTop(true, 'screen-saver');
  mainWindow.setIgnoreMouseEvents(true, { forward: true });

  mainWindow.loadFile(path.join(__dirname, 'renderer', 'index.html'));

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

ipcMain.on('set-ignore-mouse', (_event, ignore) => {
  if (mainWindow) {
    mainWindow.setIgnoreMouseEvents(!!ignore, { forward: true });
  }
});

ipcMain.handle('get-window-bounds', () => {
  if (!mainWindow) return null;
  const b = mainWindow.getBounds();
  return { x: b.x, y: b.y, width: b.width, height: b.height };
});

app.whenReady().then(() => {
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});