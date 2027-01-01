const streamListEl = document.getElementById("streamList");
const downloadsViewEl = document.getElementById("downloadsView");
const hostDotEl = document.getElementById("hostDot");
const tabStreamsBtn = document.getElementById("tabStreamsBtn");
const tabDownloadsBtn = document.getElementById("tabDownloadsBtn");
const openGuiBtn = document.getElementById("openGuiBtn");
const openFolderBtn = document.getElementById("openFolderBtn");
const clearBtn = document.getElementById("clearBtn");
const savePathTextEl = document.getElementById("savePathText");
const chooseFolderBtn = document.getElementById("chooseFolderBtn");
const autoOpenChk = document.getElementById("autoOpenChk");
const toastEl = document.getElementById("toast");

let currentTabId = null;
let cachedStreams = [];
let cachedSubtitles = [];
let showSecondaryStreams = false;

const ICON_CLOSE = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>`;
const ICON_DL = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg>`;
const ICON_COPY = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`;

function showToast(message, isError = false) {
  toastEl.textContent = message;
  toastEl.className = isError ? "toast error" : "toast";
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => {
    toastEl.className = "toast hidden";
  }, 4000);
}

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return "";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let val = bytes;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i++;
  }
  return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

function getDomain(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch (_) {
    return "";
  }
}

function buildFfmpegCommand(url, headers, filename) {
  const headerLines = Object.entries(headers || {})
    .map(([k, v]) => `${k}: ${v}`)
    .join("\\r\\n");
  const safeName = (filename || "video").replace(/"/g, "");
  if (headerLines) {
    return `ffmpeg -headers "${headerLines}\\r\\n" -i "${url}" -c copy -movflags +faststart "${safeName}.mp4"`;
  }
  return `ffmpeg -i "${url}" -c copy -movflags +faststart "${safeName}.mp4"`;
}

async function checkNativeHost() {
  const res = await chrome.runtime.sendMessage({ action: "CHECK_NATIVE_HOST" });
  if (res && res.ok) {
    hostDotEl.className = "status-dot ok";
    hostDotEl.title = "Bridge đã kết nối";
    if (res.output_dir) {
      savePathTextEl.textContent = res.output_dir;
      chooseFolderBtn.title = `Lưu tại: ${res.output_dir} (nhấn để đổi)`;
    }
    if (typeof res.auto_open === "boolean") {
      autoOpenChk.checked = res.auto_open;
    }
  } else {
    hostDotEl.className = "status-dot err";
    hostDotEl.title = (res && res.error) || "Chưa cài Bridge (chạy 1_Click_Setup.bat)";
    savePathTextEl.textContent = "Chưa cài Bridge";
  }
}

function sortSubtitlesPreferVietnamese(subtitles) {
  const list = [...(subtitles || [])];
  list.sort((a, b) => {
    const aVi = /\b(vi|vie|viet|vietnamese)\b/i.test(`${a.label} ${a.url}`) ? 1 : 0;
    const bVi = /\b(vi|vie|viet|vietnamese)\b/i.test(`${b.label} ${b.url}`) ? 1 : 0;
    return bVi - aVi;
  });
  return list;
}

function partitionStreams(streams) {
  const list = streams || [];
  if (list.length <= 1) return { primary: list, secondary: [] };

  const variantUrls = new Set();
  const masters = list.filter((s) => s.streamType === "HLS" && Array.isArray(s.variants) && s.variants.length > 0);
  for (const m of masters) {
    for (const v of m.variants) {
      variantUrls.add(v.url);
      if (v.audioUrl) variantUrls.add(v.audioUrl);
    }
  }

  const primary = [];
  const secondary = [];
  for (const s of list) {
    const isChildOfMaster = s.streamType !== "HLS" && variantUrls.has(s.url);
    const isTinyDuplicate =
      masters.length > 0 &&
      s.streamType === "M3U8" &&
      s.segmentCount > 0 &&
      s.segmentCount <= 5;
    if (isChildOfMaster || isTinyDuplicate) {
      secondary.push(s);
    } else {
      primary.push(s);
    }
  }
  if (primary.length === 0) return { primary: list, secondary: [] };
  return { primary, secondary };
}

function createStreamCard(stream, sortedSubs) {
  const card = document.createElement("div");
  card.className = "card";

  // Head
  const head = document.createElement("div");
  head.className = "card-head";

  const titleEl = document.createElement("div");
  titleEl.className = "card-title";
  titleEl.textContent = stream.title || "video";

  const rmBtn = document.createElement("button");
  rmBtn.className = "dismiss-btn";
  rmBtn.innerHTML = ICON_CLOSE;
  rmBtn.title = "Ẩn luồng này";
  rmBtn.addEventListener("click", async () => {
    const res = await chrome.runtime.sendMessage({
      action: "REMOVE_STREAM",
      tabId: currentTabId,
      url: stream.url
    });
    if (res && res.ok) renderStreams(res.streams, cachedSubtitles);
  });

  head.appendChild(titleEl);
  head.appendChild(rmBtn);

  // Meta chips
  const metaRow = document.createElement("div");
  metaRow.className = "meta-row";

  const typeChip = document.createElement("span");
  typeChip.className = "chip accent";
  typeChip.textContent = stream.streamType || "HTTP";
  metaRow.appendChild(typeChip);

  if (stream.durationText) {
    const durChip = document.createElement("span");
    durChip.className = "chip";
    durChip.textContent = stream.durationText;
    metaRow.appendChild(durChip);
  }

  const sizeChip = document.createElement("span");
  sizeChip.className = "chip";
  const updateSizeChip = (variant) => {
    let bytes = 0;
    if (variant && variant.bandwidth && stream.durationSec > 0) {
      bytes = Math.round((variant.bandwidth * stream.durationSec) / 8);
    } else {
      bytes = stream.estimatedBytes || stream.contentLength || 0;
    }
    const s = formatBytes(bytes);
    if (s) {
      sizeChip.textContent = variant || stream.estimatedBytes ? `~${s}` : s;
      sizeChip.style.display = "";
    } else if (stream.segmentCount > 0) {
      sizeChip.textContent = `${stream.segmentCount} đoạn`;
      sizeChip.style.display = "";
    } else {
      sizeChip.style.display = "none";
    }
  };
  updateSizeChip(stream.variants && stream.variants[0]);
  metaRow.appendChild(sizeChip);

  if (stream.hasEncryption) {
    const aesChip = document.createElement("span");
    aesChip.className = "chip warn";
    aesChip.textContent = "AES";
    metaRow.appendChild(aesChip);
  }

  const dom = getDomain(stream.url);
  if (dom) {
    const hostEl = document.createElement("span");
    hostEl.className = "host-text";
    hostEl.textContent = dom;
    hostEl.title = stream.url;
    metaRow.appendChild(hostEl);
  }

  card.appendChild(head);
  card.appendChild(metaRow);

  // Selectors (Quality & Subtitle)
  let qualitySelect = null;
  let subSelect = null;

  const hasVariants = Array.isArray(stream.variants) && stream.variants.length > 0;
  const hasSubs = sortedSubs.length > 0;

  if (hasVariants || hasSubs) {
    const selRow = document.createElement("div");
    selRow.className = "selectors-row";

    if (hasVariants) {
      qualitySelect = document.createElement("select");
      qualitySelect.className = "pill-select";
      for (let i = 0; i < stream.variants.length; i++) {
        const v = stream.variants[i];
        const opt = document.createElement("option");
        opt.value = String(i);
        let extra = "";
        if (v.bandwidth && stream.durationSec > 0) {
          extra = ` · ~${formatBytes(Math.round((v.bandwidth * stream.durationSec) / 8))}`;
        } else if (v.bandwidth) {
          extra = ` · ${(v.bandwidth / 1000000).toFixed(1)}Mbps`;
        }
        opt.textContent = `${v.label}${extra}`;
        qualitySelect.appendChild(opt);
      }
      qualitySelect.addEventListener("change", () => {
        const idx = parseInt(qualitySelect.value, 10);
        updateSizeChip(stream.variants[idx]);
      });
      selRow.appendChild(qualitySelect);
    }

    if (hasSubs) {
      subSelect = document.createElement("select");
      subSelect.className = "pill-select";
      for (let i = 0; i < sortedSubs.length; i++) {
        const opt = document.createElement("option");
        opt.value = String(i);
        opt.textContent = `Sub: ${sortedSubs[i].label}`;
        subSelect.appendChild(opt);
      }
      const noneOpt = document.createElement("option");
      noneOpt.value = "-1";
      noneOpt.textContent = "Không kèm phụ đề";
      subSelect.appendChild(noneOpt);
      selRow.appendChild(subSelect);
    }

    card.appendChild(selRow);
  }

  const getSelectedVariant = () => {
    if (!qualitySelect || !stream.variants) return null;
    const idx = parseInt(qualitySelect.value, 10);
    return stream.variants[idx] || null;
  };

  // Actions
  const actionsRow = document.createElement("div");
  actionsRow.className = "actions-row";

  const dlBtn = document.createElement("button");
  dlBtn.className = "btn-download";
  dlBtn.innerHTML = `${ICON_DL}<span>Tải xuống</span>`;
  dlBtn.addEventListener("click", async () => {
    const v = getSelectedVariant();
    const targetUrl = v ? v.url : stream.url;
    const audioUrl = (v && v.audioUrl) || "";
    const qLabel = v ? v.label.split(" ")[0] : "";
    const finalName = qLabel ? `${stream.title}_${qLabel}` : stream.title;
    const chosenSubs =
      subSelect && parseInt(subSelect.value, 10) >= 0 && sortedSubs[parseInt(subSelect.value, 10)]
        ? [sortedSubs[parseInt(subSelect.value, 10)]]
        : [];

    const res = await chrome.runtime.sendMessage({
      action: "DOWNLOAD_STREAM",
      mode: "auto",
      url: targetUrl,
      audioUrl,
      pageUrl: stream.pageUrl || "",
      filename: finalName,
      streamType: stream.streamType,
      headers: stream.headers || {},
      subtitles: chosenSubs
    });
    if (res && res.ok) {
      showToast(res.message || "Đang tải trong App!");
    } else {
      showToast((res && res.error) || "Chưa cài Bridge (chạy 1_Click_Setup.bat)", true);
    }
  });

  const copyBtn = document.createElement("button");
  copyBtn.className = "btn-soft";
  copyBtn.innerHTML = ICON_COPY;
  copyBtn.title = "Copy lệnh FFmpeg (kèm Headers)";
  copyBtn.addEventListener("click", async () => {
    const v = getSelectedVariant();
    const cmd = buildFfmpegCommand(v ? v.url : stream.url, stream.headers, stream.title);
    await navigator.clipboard.writeText(cmd);
    showToast("Đã copy lệnh FFmpeg");
  });

  actionsRow.appendChild(dlBtn);
  actionsRow.appendChild(copyBtn);
  card.appendChild(actionsRow);

  return card;
}

function renderStreams(streams, subtitles = []) {
  cachedStreams = streams || [];
  cachedSubtitles = subtitles || [];
  const sortedSubs = sortSubtitlesPreferVietnamese(cachedSubtitles);

  if (cachedStreams.length === 0 && sortedSubs.length === 0) {
    streamListEl.innerHTML = `
      <div class="empty-state">
        <div class="empty-title">Chưa có luồng video</div>
        <div class="empty-sub">Phát video trên trang web rồi mở lại tiện ích</div>
      </div>`;
    return;
  }

  streamListEl.innerHTML = "";
  const { primary, secondary } = partitionStreams(cachedStreams);

  for (const s of primary) {
    streamListEl.appendChild(createStreamCard(s, sortedSubs));
  }

  if (secondary.length > 0) {
    const toggleBtn = document.createElement("button");
    toggleBtn.className = "collapse-btn";
    toggleBtn.textContent = showSecondaryStreams
      ? "▴ Ẩn luồng phụ"
      : `▾ Xem thêm ${secondary.length} luồng phụ`;
    toggleBtn.addEventListener("click", () => {
      showSecondaryStreams = !showSecondaryStreams;
      renderStreams(cachedStreams, cachedSubtitles);
    });
    streamListEl.appendChild(toggleBtn);

    if (showSecondaryStreams) {
      for (const s of secondary) {
        streamListEl.appendChild(createStreamCard(s, sortedSubs));
      }
    }
  }

  // Standalone subtitles card (compact)
  if (sortedSubs.length > 0) {
    const secHdr = document.createElement("div");
    secHdr.className = "section-header";
    secHdr.innerHTML = `<span>Phụ đề rời (${sortedSubs.length})</span>`;
    streamListEl.appendChild(secHdr);

    const defaultTitle =
      cachedStreams[0] && cachedStreams[0].title ? cachedStreams[0].title : "subtitle";

    for (const sub of sortedSubs) {
      const card = document.createElement("div");
      card.className = "card";

      const head = document.createElement("div");
      head.className = "card-head";

      const titleEl = document.createElement("div");
      titleEl.className = "card-title";
      titleEl.textContent = `${defaultTitle}.srt`;

      const badge = document.createElement("span");
      badge.className = "chip ok";
      badge.textContent = sub.label || "SUB";

      head.appendChild(titleEl);
      head.appendChild(badge);

      const act = document.createElement("div");
      act.className = "actions-row";
      const dlSubBtn = document.createElement("button");
      dlSubBtn.className = "btn-soft";
      dlSubBtn.style.flex = "1";
      dlSubBtn.innerHTML = `${ICON_DL}<span>Tải riêng phụ đề .srt</span>`;
      dlSubBtn.addEventListener("click", async () => {
        const res = await chrome.runtime.sendMessage({
          action: "DOWNLOAD_SUBTITLE",
          url: sub.url,
          filename: defaultTitle,
          format: sub.format || "vtt",
          headers: sub.headers || {}
        });
        if (res && res.ok) showToast(res.message || `Đã lưu ${defaultTitle}.srt`);
        else showToast((res && res.error) || "Lỗi tải phụ đề", true);
      });
      act.appendChild(dlSubBtn);

      card.appendChild(head);
      card.appendChild(act);
      streamListEl.appendChild(card);
    }
  }
}

async function renderDownloadsView() {
  downloadsViewEl.innerHTML = `
    <div class="empty-state">
      <div class="empty-title">Đang tải danh sách...</div>
    </div>`;

  const res = await chrome.runtime.sendMessage({ action: "LIST_DOWNLOADS" });
  if (!res || !res.ok) {
    downloadsViewEl.innerHTML = `
      <div class="empty-state">
        <div class="empty-title">Chưa kết nối Bridge</div>
        <div class="empty-sub">Chạy 1_Click_Setup.bat để quản lý file</div>
      </div>`;
    return;
  }

  const files = res.files || [];
  downloadsViewEl.innerHTML = "";

  const secHdr = document.createElement("div");
  secHdr.className = "section-header";
  secHdr.innerHTML = `<span>Tệp đã lưu (${files.length})</span>`;

  const cleanBtn = document.createElement("button");
  cleanBtn.className = "text-action";
  cleanBtn.textContent = "Dọn file dở / tạm";
  cleanBtn.addEventListener("click", async () => {
    const cRes = await chrome.runtime.sendMessage({ action: "CLEAN_TEMP" });
    if (cRes && cRes.ok) {
      showToast(cRes.message || "Đã dọn sạch file tạm");
      renderDownloadsView();
    } else {
      showToast((cRes && cRes.error) || "Không dọn được file tạm", true);
    }
  });
  secHdr.appendChild(cleanBtn);
  downloadsViewEl.appendChild(secHdr);

  if (files.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.innerHTML = `
      <div class="empty-title">Thư mục đang trống</div>
      <div class="empty-sub">${res.output_dir || ""}</div>`;
    downloadsViewEl.appendChild(empty);
    return;
  }

  for (const f of files) {
    const card = document.createElement("div");
    card.className = "card";

    const head = document.createElement("div");
    head.className = "card-head";

    const titleEl = document.createElement("div");
    titleEl.className = "card-title";
    titleEl.textContent = f.name;

    head.appendChild(titleEl);

    const metaRow = document.createElement("div");
    metaRow.className = "meta-row";
    if (f.partial) {
      const pChip = document.createElement("span");
      pChip.className = "chip warn";
      pChip.textContent = "Đang dở";
      metaRow.appendChild(pChip);
    }
    const sChip = document.createElement("span");
    sChip.className = "chip";
    sChip.textContent = formatBytes(f.size) || "0 B";
    metaRow.appendChild(sChip);

    const act = document.createElement("div");
    act.className = "actions-row";

    const openBtn = document.createElement("button");
    openBtn.className = "btn-soft";
    openBtn.style.flex = "1";
    openBtn.textContent = "Mở thư mục";
    openBtn.addEventListener("click", async () => {
      await chrome.runtime.sendMessage({ action: "OPEN_FOLDER" });
    });

    const delBtn = document.createElement("button");
    delBtn.className = "btn-danger-soft";
    delBtn.textContent = "Xóa";
    delBtn.addEventListener("click", async () => {
      const delRes = await chrome.runtime.sendMessage({
        action: "DELETE_FILE",
        filename: f.name
      });
      if (delRes && delRes.ok) {
        showToast(delRes.message || `Đã xóa ${f.name}`);
        renderDownloadsView();
      } else {
        showToast((delRes && delRes.error) || "Không xóa được file", true);
      }
    });

    act.appendChild(openBtn);
    act.appendChild(delBtn);

    card.appendChild(head);
    card.appendChild(metaRow);
    card.appendChild(act);
    downloadsViewEl.appendChild(card);
  }
}

function setActiveTab(tab) {
  if (tab === "downloads") {
    tabStreamsBtn.classList.remove("active");
    tabDownloadsBtn.classList.add("active");
    streamListEl.classList.add("hidden");
    downloadsViewEl.classList.remove("hidden");
    renderDownloadsView();
  } else {
    tabDownloadsBtn.classList.remove("active");
    tabStreamsBtn.classList.add("active");
    downloadsViewEl.classList.add("hidden");
    streamListEl.classList.remove("hidden");
  }
}

tabStreamsBtn.addEventListener("click", () => setActiveTab("streams"));
tabDownloadsBtn.addEventListener("click", () => setActiveTab("downloads"));

chooseFolderBtn.addEventListener("click", async () => {
  showToast("Đang mở hộp thoại chọn thư mục...");
  const res = await chrome.runtime.sendMessage({ action: "CHOOSE_FOLDER" });
  if (res && res.ok && res.output_dir) {
    savePathTextEl.textContent = res.output_dir;
    chooseFolderBtn.title = `Lưu tại: ${res.output_dir} (nhấn để đổi)`;
    showToast(`Đã đổi nơi lưu`);
    if (tabDownloadsBtn.classList.contains("active")) renderDownloadsView();
  } else if (res && res.cancelled) {
    showToast("Đã giữ nguyên thư mục");
  } else {
    showToast((res && res.error) || "Không mở được hộp thoại", true);
  }
});

autoOpenChk.addEventListener("change", async () => {
  const res = await chrome.runtime.sendMessage({
    action: "SET_SETTINGS",
    auto_open: autoOpenChk.checked
  });
  if (res && res.ok) {
    showToast(autoOpenChk.checked ? "Sẽ tự mở phim khi tải xong" : "Đã tắt tự mở");
  }
});

openGuiBtn.addEventListener("click", async () => {
  const res = await chrome.runtime.sendMessage({ action: "OPEN_GUI" });
  if (res && res.ok) showToast("Đã mở StreamSniffer App");
  else showToast((res && res.error) || "Không mở được App", true);
});

openFolderBtn.addEventListener("click", async () => {
  const res = await chrome.runtime.sendMessage({ action: "OPEN_FOLDER" });
  if (res && res.ok) showToast("Đã mở thư mục lưu");
  else showToast((res && res.error) || "Không mở được thư mục", true);
});

clearBtn.addEventListener("click", async () => {
  if (currentTabId === null) return;
  await chrome.runtime.sendMessage({
    action: "CLEAR_STREAMS",
    tabId: currentTabId
  });
  renderStreams([], []);
  showToast("Đã xóa danh sách");
});

async function init() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) return;
  currentTabId = tab.id;

  checkNativeHost();

  const res = await chrome.runtime.sendMessage({
    action: "GET_STREAMS",
    tabId: currentTabId
  });
  if (res && res.ok) {
    renderStreams(res.streams, res.subtitles || []);
  }
}

init();
