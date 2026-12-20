// The toolbar invocation grants temporary activeTab. No startup scans or content scripts.
chrome.action.onClicked.addListener(tab => {
  if (tab.id && !tab.incognito) chrome.sidePanel.open({windowId: tab.windowId}).catch(() => {});
});
