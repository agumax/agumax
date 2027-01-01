const NATIVE_HOST_NAME = "com.agumax.streamsniffer";

const requestHeadersByReqId = new Map();
const requestHeadersByUrl = new Map();
const MAX_HEADER_CACHE = 600;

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
    const embeddedSubtitles = [];
    const audioByGroup = new Map();

    // First pass: collect AUDIO and SUBTITLES tracks
    for (const line of lines) {
      if (!line.startsWith("#EXT-X-MEDIA:")) continue;
      const uriMatch = line.match(/URI="([^"]+)"/i);
      const groupMatch = line.match(/GROUP-ID="([^"]+)"/i);
      const nameMatch = line.match(/NAME="([^"]+)"/i);
      const langMatch = line.match(/LANGUAGE="([^"]+)"/i);
      const isDefault = /DEFAULT=YES/i.test(line);

      if (line.includes("TYPE=SUBTITLES") && uriMatch) {
        try {
          embeddedSubtitles.push({
            url: new URL(uriMatch[1], baseUrl).href,
            label: (nameMatch && nameMatch[1]) || (langMatch && langMatch[1]) || "Sub",
            lang: (langMatch && langMatch[1]) || "",
            format: "hls-sub"
          });
        } catch (_) {}
      } else if (line.includes("TYPE=AUDIO") && uriMatch && groupMatch) {
        try {
          const gid = groupMatch[1];
          const absAudio = new URL(uriMatch[1], baseUrl).href;
          if (!audioByGroup.has(gid) || isDefault) {
            audioByGroup.set(gid, absAudio);
          }
        } catch (_) {}
      }
    }

    // Second pass: collect VIDEO variants and link audioUrl
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].startsWith("#EXT-X-STREAM-INF:")) {
        const attrs = lines[i].slice("#EXT-X-STREAM-INF:".length);
        const resMatch = attrs.match(/RESOLUTION=(\d+x\d+)/i);
        const bwMatch = attrs.match(/BANDWIDTH=(\d+)/i);
        const audioGrpMatch = attrs.match(/AUDIO="([^"]+)"/i);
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
            let label = "Auto";
            if (height >= 2160) label = `4K (${height}p)`;
            else if (height >= 1440) label = `2K (${height}p)`;
            else if (height > 0) label = `${height}p`;
            else if (bandwidth > 0) label = `${Math.round(bandwidth / 1000)}kbps`;
            const audioUrl =
              audioGrpMatch && audioByGroup.has(audioGrpMatch[1])
                ? audioByGroup.get(audioGrpMatch[1])
                : "";
            variants.push({
              url: absUrl,
              resolution,
              height,
              bandwidth,
              label,
              audioUrl
            });
          } catch (_) {}
        }
      }
    }

    variants.sort((a, b) => (b.height || b.bandwidth) - (a.height || a.bandwidth));
    return {
      kind: "master",
      variants,
      embeddedSubtitles,
      durationSec: 0,
      segmentCount: 0,
      hasEncryption
    };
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
    embeddedSubtitles: [],
    durationSec,
    durationText: formatDuration(durationSec),
    segmentCount,
    hasEncryption
  };
}

function sortStreamsForDisplay(streams) {
  return [...streams].sort((a, b) => {
    const aIsMaster = a.streamType === "HLS" && a.variants && a.variants.length > 0 ? 1 : 0;
    const bIsMaster = b.streamType === "HLS" && b.variants && b.variants.length > 0 ? 1 : 0;
    if (aIsMaster !== bIsMaster) return bIsMaster - aIsMaster;
    const durDiff = (b.durationSec || 0) - (a.durationSec || 0);
    if (Math.abs(durDiff) > 5) return durDiff;
    return (b.timestamp || 0) - (a.timestamp || 0);
  });
}

async function getTabStreams(tabId) {
  const key = `tab_${tabId}`;
  const data = await chrome.storage.session.get(key);
  return Array.isArray(data[key]) ? data[key] : [];
}

async function saveTabStreams(tabId, streams) {
  const key = `tab_${tabId}`;
  const sorted = sortStreamsForDisplay(streams);
  await chrome.storage.session.set({ [key]: sorted });
  const count = sorted.length;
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

  // If this is a Media playlist that belongs to an existing Master HLS variant, enrich the Master too
  if (
    (!streamInfo.variants || streamInfo.variants.length === 0) &&
    streamInfo.durationSec > 0
  ) {
    for (const s of streams) {
      if (
        Array.isArray(s.variants) &&
        s.variants.some((v) => v.url === streamInfo.url)
      ) {
        if (!s.durationSec || streamInfo.durationSec > s.durationSec) {
          s.durationSec = streamInfo.durationSec;
          s.durationText = streamInfo.durationText || formatDuration(streamInfo.durationSec);
          s.segmentCount = streamInfo.segmentCount || s.segmentCount || 0;
          const topBw = (s.variants[0] && s.variants[0].bandwidth) || 0;
          if (topBw > 0) {
            s.estimatedBytes = Math.round((topBw * s.durationSec) / 8);
          }
        }
      }
    }
  }

  const existingIdx = streams.findIndex((s) => s.url === streamInfo.url);

  if (existingIdx >= 0) {
    const existing = streams[existingIdx];
    const nextVariants =
      streamInfo.variants && streamInfo.variants.length > 0
        ? streamInfo.variants
        : existing.variants || [];
    const nextDur = streamInfo.durationSec || existing.durationSec || 0;
    const topBw = (nextVariants[0] && nextVariants[0].bandwidth) || 0;
    streams[existingIdx] = {
      ...existing,
      ...streamInfo,
      headers: { ...(existing.headers || {}), ...(streamInfo.headers || {}) },
      variants: nextVariants,
      durationSec: nextDur,
      durationText: streamInfo.durationText || existing.durationText || formatDuration(nextDur),
      segmentCount: streamInfo.segmentCount || existing.segmentCount || 0,
      estimatedBytes:
        streamInfo.estimatedBytes ||
        existing.estimatedBytes ||
        (topBw > 0 && nextDur > 0 ? Math.round((topBw * nextDur) / 8) : 0)
    };
  } else {
    const topBw =
      streamInfo.variants && streamInfo.variants[0]
        ? streamInfo.variants[0].bandwidth || 0
        : 0;
    const dur = streamInfo.durationSec || 0;
    streams.unshift({
      id: `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
      timestamp: Date.now(),
      estimatedBytes: topBw > 0 && dur > 0 ? Math.round((topBw * dur) / 8) : 0,
      ...streamInfo
    });
    if (streams.length > 40) streams.length = 40;
  }

  await saveTabStreams(tabId, streams);
}

async function getTabSubtitles(tabId) {
  const key = `tab_${tabId}_subs`;
  const data = await chrome.storage.session.get(key);
  return Array.isArray(data[key]) ? data[key] : [];
}

async function saveTabSubtitles(tabId, subs) {
  const key = `tab_${tabId}_subs`;
  await chrome.storage.session.set({ [key]: subs });
}

function guessSubtitleLabel(url, explicitLabel) {
  if (explicitLabel) return explicitLabel;
  const clean = url.split("?")[0];
  const file = clean.split("/").pop() || "sub";
  const lower = url.toLowerCase();
  let lang = "";
  if (/\b(vi|vie|viet|vietnamese)\b/i.test(lower)) lang = "VI";
  else if (/\b(en|eng|english)\b/i.test(lower)) lang = "EN";
  else if (/\b(zh|chi|cn|chs|cht)\b/i.test(lower)) lang = "ZH";
  const extMatch = file.match(/\.(vtt|srt|ass|ssa)$/i);
  const ext = extMatch ? extMatch[1].toUpperCase() : "SUB";
  return lang ? `${lang} (${ext})` : `${file.slice(0, 24)} (${ext})`;
}

async function upsertSubtitle(tabId, subInfo) {
  if (tabId < 0 || !subInfo || !subInfo.url) return;
  const subs = await getTabSubtitles(tabId);
  const idx = subs.findIndex((s) => s.url === subInfo.url);
  const entry = {
    url: subInfo.url,
    label: guessSubtitleLabel(subInfo.url, subInfo.label),
    format: subInfo.format || "vtt",
    headers: subInfo.headers || {}
  };
  if (idx >= 0) {
    subs[idx] = {
      ...subs[idx],
      ...entry,
      headers: { ...(subs[idx].headers || {}), ...(entry.headers || {}) }
    };
  } else {
    subs.unshift(entry);
    if (subs.length > 20) subs.length = 20;
  }
  await saveTabSubtitles(tabId, subs);
}

function getHeaderValue(headers, name) {
  if (!Array.isArray(headers)) return "";
  const lower = name.toLowerCase();
  const found = headers.find((h) => (h.name || "").toLowerCase() === lower);
  return found ? found.value || "" : "";
}

function looksLikeSegmentUrl(url) {
  const clean = url.split("?")[0].toLowerCase();
  return /\.(ts|m4s|aac|key)$/i.test(clean);
}

async function enrichMasterDuration(tabId, masterEntry, parsedMaster, headers) {
  if (!parsedMaster.variants || parsedMaster.variants.length === 0) return;
  const topUrl = parsedMaster.variants[0].url;
  try {
    const resp = await fetch(topUrl, { credentials: "include" });
    if (!resp.ok) return;
    const text = await resp.text();
    if (!text.trimStart().startsWith("#EXTM3U")) return;
    const subParsed = parseM3U8(text, topUrl);
    if (subParsed.durationSec > 0) {
      const topBw = parsedMaster.variants[0].bandwidth || 0;
      await upsertStream(tabId, {
        ...masterEntry,
        streamType: "HLS",
        variants: parsedMaster.variants,
        durationSec: subParsed.durationSec,
        durationText: subParsed.durationText,
        segmentCount: subParsed.segmentCount,
        estimatedBytes: topBw > 0 ? Math.round((topBw * subParsed.durationSec) / 8) : 0,
        hasEncryption: parsedMaster.hasEncryption || subParsed.hasEncryption
      });
    }
  } catch (_) {}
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

// 2. Detect media streams & subtitles on response headers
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

    const isSubtitle =
      /\.(vtt|srt|ass|ssa)$/i.test(cleanUrl) ||
      contentType.includes("text/vtt") ||
      contentType.includes("subrip");

    if (isSubtitle && !/\/(seg|chunk|part)[-_]?\d+\.vtt$/i.test(cleanUrl)) {
      const extMatch = cleanUrl.match(/\.(vtt|srt|ass|ssa)$/i);
      const format = extMatch ? extMatch[1].toLowerCase() : "vtt";
      upsertSubtitle(details.tabId, { url, format, headers });
      return;
    }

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
        segmentCount: 0,
        hasEncryption: false
      };

      await upsertStream(details.tabId, baseEntry);

      if (isM3U8) {
        try {
          const resp = await fetch(url, { credentials: "include" });
          if (resp.ok) {
            const text = await resp.text();
            if (text.trimStart().startsWith("#EXTM3U")) {
              const parsed = parseM3U8(text, url);
              const updatedEntry = {
                ...baseEntry,
                streamType: parsed.kind === "master" ? "HLS" : "M3U8",
                variants: parsed.variants,
                durationSec: parsed.durationSec,
                durationText: parsed.durationText || "",
                segmentCount: parsed.segmentCount || 0,
                hasEncryption: parsed.hasEncryption
              };
              await upsertStream(details.tabId, updatedEntry);
              for (const sub of parsed.embeddedSubtitles || []) {
                await upsertSubtitle(details.tabId, { ...sub, headers });
              }
              if (parsed.kind === "master") {
                await enrichMasterDuration(details.tabId, updatedEntry, parsed, headers);
              }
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
  chrome.storage.session.remove([`tab_${tabId}`, `tab_${tabId}_subs`]);
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.url) {
    saveTabStreams(tabId, []);
    saveTabSubtitles(tabId, []);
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

    (async () => {
      const entry = {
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
        segmentCount: parsed.segmentCount || 0,
        hasEncryption: parsed.hasEncryption
      };
      await upsertStream(tabId, entry);
      for (const sub of parsed.embeddedSubtitles || []) {
        await upsertSubtitle(tabId, { ...sub, headers });
      }
      if (parsed.kind === "master") {
        enrichMasterDuration(tabId, entry, parsed, headers);
      }
      sendResponse({ ok: true });
    })();
    return true;
  }

  if (msg.action === "SNIFFED_SUBTITLE" && sender.tab && sender.tab.id >= 0) {
    const tabId = sender.tab.id;
    const headers = requestHeadersByUrl.get(msg.url) || {
      Referer: msg.pageUrl || sender.tab.url || ""
    };
    upsertSubtitle(tabId, {
      url: msg.url,
      label: msg.label || "",
      format: "vtt",
      headers
    }).then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg.action === "GET_STREAMS") {
    Promise.all([getTabStreams(msg.tabId), getTabSubtitles(msg.tabId)]).then(
      ([streams, subtitles]) => sendResponse({ ok: true, streams, subtitles })
    );
    return true;
  }

  if (msg.action === "CLEAR_STREAMS") {
    Promise.all([
      saveTabStreams(msg.tabId, []),
      saveTabSubtitles(msg.tabId, [])
    ]).then(() => sendResponse({ ok: true }));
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
      audioUrl: msg.audioUrl || "",
      pageUrl: msg.pageUrl || "",
      filename: sanitizeFilename(msg.filename),
      streamType: msg.streamType || "HLS",
      headers: msg.headers || {},
      subtitles: Array.isArray(msg.subtitles) ? msg.subtitles : []
    }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.action === "DOWNLOAD_SUBTITLE") {
    sendNativeMessage({
      action: "download_subtitle",
      url: msg.url,
      filename: sanitizeFilename(msg.filename),
      format: msg.format || "vtt",
      headers: msg.headers || {}
    }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.action === "REMOVE_STREAM") {
    getTabStreams(msg.tabId).then(async (streams) => {
      const next = streams.filter((s) => s.url !== msg.url);
      await saveTabStreams(msg.tabId, next);
      sendResponse({ ok: true, streams: next });
    });
    return true;
  }

  if (msg.action === "OPEN_GUI") {
    sendNativeMessage({ action: "open_gui" }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.action === "OPEN_FOLDER") {
    sendNativeMessage({ action: "open_folder" }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.action === "CHOOSE_FOLDER") {
    sendNativeMessage({ action: "choose_folder" }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.action === "SET_SETTINGS") {
    sendNativeMessage({
      action: "set_settings",
      auto_open: msg.auto_open
    }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.action === "LIST_DOWNLOADS") {
    sendNativeMessage({ action: "list_downloads" }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.action === "DELETE_FILE") {
    sendNativeMessage({ action: "delete_file", filename: msg.filename }).then((res) =>
      sendResponse(res)
    );
    return true;
  }

  if (msg.action === "CLEAN_TEMP") {
    sendNativeMessage({ action: "clean_temp" }).then((res) => sendResponse(res));
    return true;
  }

  return false;
});
