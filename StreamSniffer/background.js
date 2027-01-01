const NATIVE_HOST_NAME = "com.agumax.streamsniffer";

// Bounded caches in memory (persisted per-tab streams in chrome.storage.session)
const requestHeadersByReqId = new Map();
const requestHeadersByUrl = new Map();
const MAX_HEADER_CACHE = 500;

function trimMap(map, maxSize) {
  while (map.size > maxSize) {
    const firstKey = map.keys().next().value;
    map.delete(firstKey);
  }
}

function sanitizeFilename(name) {
  return (name || "video")
    .replace(/[<>:"/\\|?*\x00-\x1F]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 120) || "video";
}

function formatDuration(seconds) {
  if (!seconds || !isFinite(seconds) || seconds <= 0) return "";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

function extractImportantHeaders(headersArray) {
  const result = {};
  if (!Array.isArray(headersArray)) return result;
  const wanted = new Set([
    "referer",
    "origin",
    "user-agent",
    "cookie",
    "authorization"
  ]);
  for (const h of headersArray) {
    const lower = (h.name || "").toLowerCase();
    if (wanted.has(lower) && h.value) {
      result[h.name] = h.value;
    }
  }
  return result;
}

function parseM3U8(text, baseUrl) {
  const lines = text.split(/\r?\n/).map((l) => l.trim());
  const isMaster = lines.some((l) => l.startsWith("#EXT-X-STREAM-INF"));
  const hasEncryption = lines.some(
    (l) => l.startsWith("#EXT-X-KEY") && !l.includes("METHOD=NONE")
  );

  if (isMaster) {
    const variants = [];
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].startsWith("#EXT-X-STREAM-INF:")) {
        const attrs = lines[i].slice("#EXT-X-STREAM-INF:".length);
        const resMatch = attrs.match(/RESOLUTION=(\d+x\d+)/i);
        const bwMatch = attrs.match(/BANDWIDTH=(\d+)/i);
        let uri = "";
        for (let j = i + 1; j < lines.length; j++) {
          if (lines[j] && !lines[j].startsWith("#")) {
            uri = lines[j];
            break;
          }
        }
        if (uri) {
          try {
            const absUrl = new URL(uri, baseUrl).href;
            const resolution = resMatch ? resMatch[1] : "";
            const height = resolution ? parseInt(resolution.split("x")[1], 10) : 0;
            const bandwidth = bwMatch ? parseInt(bwMatch[1], 10) : 0;
            const label = height
              ? `${height}p`
              : bandwidth
              ? `${Math.round(bandwidth / 1000)}kbps`
              : "Auto";
            variants.push({
              url: absUrl,
              resolution,
              height,
              bandwidth,
              label
            });
          } catch (_) {}
        }
      }
    }
    variants.sort((a, b) => (b.height || b.bandwidth) - (a.height || a.bandwidth));
    return { kind: "master", variants, durationSec: 0, hasEncryption };
  }

  // Media playlist
  let durationSec = 0;
  let segmentCount = 0;
  for (const line of lines) {
    if (line.startsWith("#EXTINF:")) {
      const val = parseFloat(line.slice("#EXTINF:".length).split(",")[0]);
      if (!isNaN(val)) {
        durationSec += val;
        segmentCount++;
      }
    }
  }
  return {
    kind: "media",
    variants: [],
    durationSec,
    durationText: formatDuration(durationSec),
    segmentCount,
    hasEncryption
  };
}

async function getTabStreams(tabId) {
  const key = `tab_${tabId}`;
  const data = await chrome.storage.session.get(key);
  return Array.isArray(data[key]) ? data[key] : [];
}

async function saveTabStreams(tabId, streams) {
  const key = `tab_${tabId}`;
  await chrome.storage.session.set({ [key]: streams });
  const count = streams.length;
  try {
    await chrome.action.setBadgeText({
      tabId,
      text: count > 0 ? String(count) : ""
    });
    await chrome.action.setBadgeBackgroundColor({
      tabId,
      color: "#00bcd4"
    });
  } catch (_) {}
}

async function upsertStream(tabId, streamInfo) {
  if (tabId < 0) return;
  const streams = await getTabStreams(tabId);
  const existingIdx = streams.findIndex((s) => s.url === streamInfo.url);

  if (existingIdx >= 0) {
    const existing = streams[existingIdx];
    streams[existingIdx] = {
      ...existing,
      ...streamInfo,
      headers: { ...(existing.headers || {}), ...(streamInfo.headers || {}) },
      variants:
        streamInfo.variants && streamInfo.variants.length > 0
          ? streamInfo.variants
          : existing.variants || [],
      durationSec: streamInfo.durationSec || existing.durationSec || 0,
      durationText: streamInfo.durationText || existing.durationText || ""
    };
  } else {
    streams.unshift({
      id: `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
      timestamp: Date.now(),
      ...streamInfo
    });
    if (streams.length > 40) streams.length = 40;
  }

  await saveTabStreams(tabId, streams);
}

function getHeaderValue(headers, name) {
  if (!Array.isArray(headers)) return "";
  const lower = name.toLowerCase();
  const found = headers.find((h) => (h.name || "").toLowerCase() === lower);
  return found ? found.value || "" : "";
}

function looksLikeSegmentUrl(url) {
  const clean = url.split("?")[0].toLowerCase();
  return /\.(ts|m4s|aac|vtt|srt|key)$/i.test(clean);
}

// 1. Capture outgoing request headers
chrome.webRequest.onBeforeSendHeaders.addListener(
  (details) => {
    if (details.tabId < 0) return;
    if (details.initiator && details.initiator.startsWith("chrome-extension://")) {
      return;
    }
    const headers = extractImportantHeaders(details.requestHeaders);
    requestHeadersByReqId.set(details.requestId, headers);
    requestHeadersByUrl.set(details.url, headers);
    trimMap(requestHeadersByReqId, MAX_HEADER_CACHE);
    trimMap(requestHeadersByUrl, MAX_HEADER_CACHE);
  },
  { urls: ["<all_urls>"] },
  ["requestHeaders", "extraHeaders"]
);

// 2. Detect media streams on response headers
chrome.webRequest.onHeadersReceived.addListener(
  (details) => {
    if (details.tabId < 0) return;
    if (details.initiator && details.initiator.startsWith("chrome-extension://")) {
      return;
    }
    if (details.statusCode < 200 || details.statusCode >= 400) return;

    const url = details.url;
    const cleanUrl = url.split("?")[0].toLowerCase();
    const contentType = getHeaderValue(details.responseHeaders, "content-type").toLowerCase();
    const contentLength = parseInt(
      getHeaderValue(details.responseHeaders, "content-length") || "0",
      10
    );

    const headers =
      requestHeadersByReqId.get(details.requestId) ||
      requestHeadersByUrl.get(url) ||
      {};

    const isM3U8 =
      cleanUrl.endsWith(".m3u8") ||
      url.toLowerCase().includes(".m3u8?") ||
      contentType.includes("mpegurl");

    const isMPD =
      cleanUrl.endsWith(".mpd") ||
      contentType.includes("dash+xml");

    const isDirectVideo =
      !looksLikeSegmentUrl(url) &&
      (contentType.startsWith("video/") ||
        /\.(mp4|mkv|webm|mov|flv|mpeg|mpg)$/i.test(cleanUrl)) &&
      (contentLength === 0 || contentLength > 512 * 1024);

    if (!isM3U8 && !isMPD && !isDirectVideo) return;

    const streamType = isM3U8 ? "HLS" : isMPD ? "DASH" : "HTTP";

    chrome.tabs.get(details.tabId, async (tab) => {
      const pageTitle = tab && tab.title ? sanitizeFilename(tab.title) : "video";
      const baseEntry = {
        url,
        streamType,
        title: pageTitle,
        pageUrl: (tab && tab.url) || "",
        contentType,
        contentLength,
        headers,
        variants: [],
        durationSec: 0,
        durationText: "",
        hasEncryption: false
      };

      await upsertStream(details.tabId, baseEntry);

      // Enrich M3U8 metadata asynchronously
      if (isM3U8) {
        try {
          const resp = await fetch(url);
          if (resp.ok) {
            const text = await resp.text();
            if (text.trimStart().startsWith("#EXTM3U")) {
              const parsed = parseM3U8(text, url);
              await upsertStream(details.tabId, {
                ...baseEntry,
                streamType: parsed.kind === "master" ? "HLS" : "M3U8",
                variants: parsed.variants,
                durationSec: parsed.durationSec,
                durationText: parsed.durationText || "",
                hasEncryption: parsed.hasEncryption
              });
            }
          }
        } catch (_) {}
      }
    });
  },
  { urls: ["<all_urls>"] },
  ["responseHeaders"]
);

// Tab lifecycle cleanup
chrome.tabs.onRemoved.addListener((tabId) => {
  chrome.storage.session.remove(`tab_${tabId}`);
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.url) {
    saveTabStreams(tabId, []);
  }
});

// Send command to Windows Native Messaging Host
function sendNativeMessage(payload) {
  return new Promise((resolve) => {
    try {
      chrome.runtime.sendNativeMessage(NATIVE_HOST_NAME, payload, (response) => {
        if (chrome.runtime.lastError) {
          resolve({
            ok: false,
            error: chrome.runtime.lastError.message || "Native host not connected"
          });
        } else {
          resolve(response || { ok: true });
        }
      });
    } catch (err) {
      resolve({ ok: false, error: err.message || String(err) });
    }
  });
}

// Message handler from content_bridge.js & popup.js
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || !msg.action) return false;

  if (msg.action === "SNIFFED_M3U8" && sender.tab && sender.tab.id >= 0) {
    const tabId = sender.tab.id;
    const headers = requestHeadersByUrl.get(msg.url) || {
      Referer: msg.pageUrl || sender.tab.url || ""
    };
    const parsed = parseM3U8(msg.playlistText || "", msg.url);
    const title = sanitizeFilename(msg.pageTitle || sender.tab.title || "video");

    upsertStream(tabId, {
      url: msg.url,
      streamType: parsed.kind === "master" ? "HLS" : "M3U8",
      title,
      pageUrl: msg.pageUrl || sender.tab.url || "",
      contentType: "application/vnd.apple.mpegurl",
      contentLength: 0,
      headers,
      variants: parsed.variants,
      durationSec: parsed.durationSec,
      durationText: parsed.durationText || "",
      hasEncryption: parsed.hasEncryption
    }).then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg.action === "GET_STREAMS") {
    getTabStreams(msg.tabId).then((streams) => sendResponse({ ok: true, streams }));
    return true;
  }

  if (msg.action === "CLEAR_STREAMS") {
    saveTabStreams(msg.tabId, []).then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg.action === "CHECK_NATIVE_HOST") {
    sendNativeMessage({ action: "ping" }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.action === "DOWNLOAD_STREAM") {
    sendNativeMessage({
      action: "download",
      mode: msg.mode || "auto",
      url: msg.url,
      filename: sanitizeFilename(msg.filename),
      streamType: msg.streamType || "HLS",
      headers: msg.headers || {}
    }).then((res) => sendResponse(res));
    return true;
  }

  return false;
});
