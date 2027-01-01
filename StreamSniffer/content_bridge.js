const seenTracks = new Set();

function reportTrack(el) {
  try {
    if (!el || el.tagName !== "TRACK") return;
    const src = el.getAttribute("src") || el.src;
    if (!src) return;
    const absUrl = new URL(src, window.location.href).href;
    if (seenTracks.has(absUrl)) return;
    seenTracks.add(absUrl);

    const label = el.getAttribute("label") || el.getAttribute("srclang") || "";
    chrome.runtime.sendMessage({
      action: "SNIFFED_SUBTITLE",
      url: absUrl,
      label,
      pageUrl: window.location.href,
      pageTitle: document.title || ""
    });
  } catch (_) {}
}

function scanTracks(root) {
  if (!root || !root.querySelectorAll) return;
  root.querySelectorAll("track[src]").forEach(reportTrack);
}

window.addEventListener("message", (event) => {
  if (event.source !== window) return;
  const data = event.data;
  if (!data || !data.__streamSniffer) return;

  try {
    chrome.runtime.sendMessage({
      action: data.type === "SUBTITLE_SNIFFED" ? "SNIFFED_SUBTITLE" : "SNIFFED_M3U8",
      url: data.url,
      playlistText: data.playlistText,
      pageUrl: data.pageUrl,
      pageTitle: data.pageTitle || document.title || ""
    });
  } catch (_) {}
});

if (document.documentElement) {
  scanTracks(document);
  const observer = new MutationObserver((mutations) => {
    for (const m of mutations) {
      for (const node of m.addedNodes) {
        if (node.nodeType === 1) {
          if (node.tagName === "TRACK") reportTrack(node);
          else scanTracks(node);
        }
      }
    }
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });
}
