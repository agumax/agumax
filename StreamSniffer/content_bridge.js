window.addEventListener("message", (event) => {
  if (event.source !== window) return;
  const data = event.data;
  if (!data || !data.__streamSniffer) return;

  try {
    chrome.runtime.sendMessage({
      action: "SNIFFED_M3U8",
      url: data.url,
      playlistText: data.playlistText,
      pageUrl: data.pageUrl,
      pageTitle: data.pageTitle || document.title || ""
    });
  } catch (_) {
    // Extension context invalidated
  }
});
