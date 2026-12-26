const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('vnDesktop', {
  isElectron: true,
  platform: process.platform,
  chooseDirectory: (defaultPath) => ipcRenderer.invoke('choose-directory', defaultPath),
  chooseFile: (defaultPath) => ipcRenderer.invoke('choose-file', defaultPath),
  openExternal: (url) => ipcRenderer.invoke('open-external', url),
  openPath: (p) => ipcRenderer.invoke('open-path', p),
  showItemInFolder: (p) => ipcRenderer.invoke('show-item-in-folder', p),
  openExtensionsPage: (browser) => ipcRenderer.invoke('open-extensions-page', browser),
  getAutostart: () => ipcRenderer.invoke('get-autostart'),
  setAutostart: (enabled) => ipcRenderer.invoke('set-autostart', enabled),
  copyText: (text) => ipcRenderer.invoke('copy-text', text),
  reloadHotkeys: () => ipcRenderer.invoke('reload-hotkeys'),
  getHotkeyStatus: () => ipcRenderer.invoke('get-hotkey-status'),
  testOpenPopup: (mode) => ipcRenderer.invoke('test-open-popup', mode),
  closePopupWindow: () => ipcRenderer.send('close-popup-window'),
  setPopupHeight: (h) => ipcRenderer.send('set-popup-height', h),
  onNavigateTab: (callback) => {
    ipcRenderer.on('navigate-tab', (_e, tab) => callback(tab));
  },
});
