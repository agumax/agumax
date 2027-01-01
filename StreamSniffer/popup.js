const streamListEl = document.getElementById("streamList");
const downloadsViewEl = document.getElementById("downloadsView");
const hostStatusEl = document.getElementById("hostStatus");
const openGuiBtn = document.getElementById("openGuiBtn");
const openFolderBtn = document.getElementById("openFolderBtn");
const downloadsTabBtn = document.getElementById("downloadsTabBtn");
const clearBtn = document.getElementById("clearBtn");
const savePathTextEl = document.getElementById("savePathText");
const chooseFolderBtn = document.getElementById("chooseFolderBtn");
const autoOpenChk = document.getElementById("autoOpenChk");
const toastEl = document.getElementById("toast");

let currentTabId = null;
let cachedStreams = [];
let cachedSubtitles = [];
let showingDownloads = false;

function showToast(message, isError = false) {
  toastEl.textContent = message;
  toastEl.className = isError ? "toast error" : "toast";
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => {
    toastEl.className = "toast hidden";
  }, 4500);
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

function getBadgeClass(type) {
  switch ((type || "").toUpperCase()) {
    case "HLS":
      return "badge-hls";
    case "M3U8":
      return "badge-m3u8";
    case "DASH":
      return "badge-dash";
    default:
      return "badge-http";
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
    hostStatusEl.textContent = "Bridge OK";
    hostStatusEl.className = "status-pill status-ok";
    hostStatusEl.title = `Kết nối thành công${res.iload_found ? " (iLoad OK)" : ""}`;
    if (res.output_dir) {
      savePathTextEl.textContent = res.output_dir;
      savePathTextEl.title = res.output_dir;
    }
    if (typeof res.auto_open === "boolean") {
      autoOpenChk.checked = res.auto_open;
    }
  } else {
    hostStatusEl.textContent = "Chưa cài Bridge";
    hostStatusEl.className = "status-pill status-err";
    hostStatusEl.title = (res && res.error) || "Chưa cài đặt Native Host trên Windows";
    savePathTextEl.textContent = "Chưa kết nối Bridge";
  }
}

function sortSubtitlesPreferVietnamese(subtitles) {
  const list = [...(subtitles || [])];
  list.sort((a, b) => {
    const aVi = /\b(vi|vie|viet)\b/i.test(`${a.label} ${a.url}`) ? 1 : 0;
    const bVi = /\b(vi|vie|viet)\b/i.test(`${b.label} ${b.url}`) ? 1 : 0;
    return bVi - aVi;
  });
  return list;
}

function renderStreams(streams, subtitles = []) {
  cachedStreams = streams || [];
  cachedSubtitles = subtitles || [];
  const sortedSubs = sortSubtitlesPreferVietnamese(cachedSubtitles);

  if (cachedStreams.length === 0 && sortedSubs.length === 0) {
    streamListEl.innerHTML = `
      <div class="empty-state">
        Chưa bắt được stream hay phụ đề nào ở tab này.<br />
        Hãy bấm Play video trên trang web rồi mở lại.
      </div>`;
    return;
  }

  streamListEl.innerHTML = "";

  for (const stream of cachedStreams) {
    const card = document.createElement("div");
    card.className = "stream-card";

    const top = document.createElement("div");
    top.className = "card-top";

    const badges = document.createElement("div");
    badges.className = "badges";

    const typeBadge = document.createElement("span");
    typeBadge.className = `badge ${getBadgeClass(stream.streamType)}`;
    typeBadge.textContent = stream.streamType || "HTTP";
    badges.appendChild(typeBadge);

    if (stream.durationText) {
      const durBadge = document.createElement("span");
      durBadge.className = "badge badge-dur";
      durBadge.textContent = stream.durationText;
      badges.appendChild(durBadge);
    }

    const sizeBadge = document.createElement("span");
    sizeBadge.className = "badge badge-dur";
    const updateSizeBadge = (variant) => {
      let bytes = 0;
      if (variant && variant.bandwidth && stream.durationSec > 0) {
        bytes = Math.round((variant.bandwidth * stream.durationSec) / 8);
      } else {
        bytes = stream.estimatedBytes || stream.contentLength || 0;
      }
      const s = formatBytes(bytes);
      if (s) {
        sizeBadge.textContent = variant || stream.estimatedBytes ? `~${s}` : s;
        sizeBadge.style.display = "";
      } else if (stream.segmentCount > 0) {
        sizeBadge.textContent = `${stream.segmentCount} đoạn`;
        sizeBadge.style.display = "";
      } else {
        sizeBadge.style.display = "none";
      }
    };
    updateSizeBadge(stream.variants && stream.variants[0]);
    badges.appendChild(sizeBadge);

    if (stream.hasEncryption) {
      const aesBadge = document.createElement("span");
      aesBadge.className = "badge badge-aes";
      aesBadge.textContent = "AES";
      badges.appendChild(aesBadge);
    }

    const rmBtn = document.createElement("button");
    rmBtn.className = "remove-btn";
    rmBtn.textContent = "✕";
    rmBtn.title = "Xóa link này khỏi danh sách";
    rmBtn.addEventListener("click", async () => {
      const res = await chrome.runtime.sendMessage({
        action: "REMOVE_STREAM",
        tabId: currentTabId,
        url: stream.url
      });
      if (res && res.ok) {
        renderStreams(res.streams, cachedSubtitles);
      }
    });
    badges.appendChild(rmBtn);

    const titleEl = document.createElement("div");
    titleEl.className = "stream-title";
    titleEl.textContent = stream.title || "video";

    top.appendChild(titleEl);
    top.appendChild(badges);

    const urlEl = document.createElement("div");
    urlEl.className = "stream-url";
    urlEl.textContent = stream.url;
    urlEl.title = stream.url;

    let subSelect = null;
    let subRow = null;
    if (sortedSubs.length > 0) {
      subRow = document.createElement("div");
      subRow.className = "sub-row";

      const subLbl = document.createElement("span");
      subLbl.textContent = "Phụ đề (.srt):";

      subSelect = document.createElement("select");
      subSelect.className = "sub-select";

      for (let i = 0; i < sortedSubs.length; i++) {
        const opt = document.createElement("option");
        opt.value = String(i);
        opt.textContent = `${sortedSubs[i].label} → .srt`;
        subSelect.appendChild(opt);
      }

      const noneOpt = document.createElement("option");
      noneOpt.value = "-1";
      noneOpt.textContent = "Không tải phụ đề";
      subSelect.appendChild(noneOpt);

      subRow.appendChild(subLbl);
      subRow.appendChild(subSelect);
    }

    const controls = document.createElement("div");
    controls.className = "card-controls";

    let qualitySelect = null;
    if (Array.isArray(stream.variants) && stream.variants.length > 0) {
      qualitySelect = document.createElement("select");
      qualitySelect.className = "quality-select";
      for (let i = 0; i < stream.variants.length; i++) {
        const v = stream.variants[i];
        const opt = document.createElement("option");
        opt.value = String(i);
        let extra = "";
        if (v.bandwidth && stream.durationSec > 0) {
          extra = ` · ~${formatBytes(Math.round((v.bandwidth * stream.durationSec) / 8))}`;
        } else if (v.bandwidth) {
          extra = ` · ${(v.bandwidth / 1000000).toFixed(1)}Mbps`;
        } else if (v.resolution) {
          extra = ` (${v.resolution})`;
        }
        opt.textContent = `${v.label}${extra}`;
        qualitySelect.appendChild(opt);
      }
      qualitySelect.addEventListener("change", () => {
        const idx = parseInt(qualitySelect.value, 10);
        updateSizeBadge(stream.variants[idx]);
      });
      controls.appendChild(qualitySelect);
    }

    const getSelectedVariant = () => {
      if (!qualitySelect || !stream.variants) return null;
      const idx = parseInt(qualitySelect.value, 10);
      return stream.variants[idx] || null;
    };

    const getSelectedUrl = () => {
      const v = getSelectedVariant();
      return v ? v.url : stream.url;
    };

    const getSelectedAudioUrl = () => {
      const v = getSelectedVariant();
      return (v && v.audioUrl) || "";
    };

    const getSelectedLabel = () => {
      const v = getSelectedVariant();
      return v ? v.label : "";
    };

    const getSelectedSubtitles = () => {
      if (!subSelect) return [];
      const idx = parseInt(subSelect.value, 10);
      if (isNaN(idx) || idx < 0 || !sortedSubs[idx]) return [];
      return [sortedSubs[idx]];
    };

    // Single concise Download button: downloads full movie + audio + .srt + auto-mux + auto-open
    const downloadBtn = document.createElement("button");
    downloadBtn.className = "btn-primary";
    downloadBtn.textContent = "⬇ Download";
    downloadBtn.title = "Tải trọn bộ video + phụ đề .srt, tự nối thành .mp4 và mở lên";
    downloadBtn.addEventListener("click", async () => {
      const targetUrl = getSelectedUrl();
      const audioUrl = getSelectedAudioUrl();
      const qLabel = getSelectedLabel();
      const finalName = qLabel ? `${stream.title}_${qLabel}` : stream.title;
      const chosenSubs = getSelectedSubtitles();
      const res = await chrome.runtime.sendMessage({
        action: "DOWNLOAD_STREAM",
        mode: "auto",
        url: targetUrl,
        audioUrl,
        filename: finalName,
        streamType: stream.streamType,
        headers: stream.headers || {},
        subtitles: chosenSubs
      });
      if (res && res.ok) {
        showToast(res.message || "Đang tải trọn bộ tốc độ cao!");
      } else {
        showToast(
          `Lỗi Bridge: ${(res && res.error) || "Hãy chạy 1_Click_Setup.bat"}`,
          true
        );
      }
    });

    const copyBtn = document.createElement("button");
    copyBtn.className = "icon-btn";
    copyBtn.textContent = "📋";
    copyBtn.title = "Copy lệnh FFmpeg (kèm Headers)";
    copyBtn.addEventListener("click", async () => {
      const cmd = buildFfmpegCommand(
        getSelectedUrl(),
        stream.headers,
        stream.title
      );
      await navigator.clipboard.writeText(cmd);
      showToast("Đã copy lệnh FFmpeg kèm Headers!");
    });

    controls.appendChild(downloadBtn);
    controls.appendChild(copyBtn);

    card.appendChild(top);
    card.appendChild(urlEl);
    if (subRow) card.appendChild(subRow);
    card.appendChild(controls);
    streamListEl.appendChild(card);
  }

  // Standalone subtitles section
  if (sortedSubs.length > 0) {
    const label = document.createElement("div");
    label.className = "section-label";
    label.textContent = `Phụ đề bắt được (${sortedSubs.length})`;
    streamListEl.appendChild(label);

    const defaultTitle =
      cachedStreams[0] && cachedStreams[0].title ? cachedStreams[0].title : "subtitle";

    for (const sub of sortedSubs) {
      const card = document.createElement("div");
      card.className = "stream-card";

      const top = document.createElement("div");
      top.className = "card-top";

      const titleEl = document.createElement("div");
      titleEl.className = "stream-title";
      titleEl.textContent = `${defaultTitle}.srt`;

      const badges = document.createElement("div");
      badges.className = "badges";
      const subBadge = document.createElement("span");
      subBadge.className = "badge badge-sub";
      subBadge.textContent = sub.label || "SUB";
      badges.appendChild(subBadge);

      top.appendChild(titleEl);
      top.appendChild(badges);

      const urlEl = document.createElement("div");
      urlEl.className = "stream-url";
      urlEl.textContent = sub.url;
      urlEl.title = sub.url;

      const controls = document.createElement("div");
      controls.className = "card-controls";

      const dlSubBtn = document.createElement("button");
      dlSubBtn.className = "btn-secondary";
      dlSubBtn.textContent = "⬇ Tải riêng file .srt";
      dlSubBtn.addEventListener("click", async () => {
        const res = await chrome.runtime.sendMessage({
          action: "DOWNLOAD_SUBTITLE",
          url: sub.url,
          filename: defaultTitle,
          format: sub.format || "vtt",
          headers: sub.headers || {}
        });
        if (res && res.ok) {
          showToast(res.message || `Đã lưu ${defaultTitle}.srt!`);
        } else {
          showToast((res && res.error) || "Lỗi tải phụ đề", true);
        }
      });

      controls.appendChild(dlSubBtn);
      card.appendChild(top);
      card.appendChild(urlEl);
      card.appendChild(controls);
      streamListEl.appendChild(card);
    }
  }
}

async function renderDownloadsView() {
  downloadsViewEl.innerHTML = `<div class="empty-state">Đang tải danh sách file...</div>`;
  const res = await chrome.runtime.sendMessage({ action: "LIST_DOWNLOADS" });
  if (!res || !res.ok) {
    downloadsViewEl.innerHTML = `<div class="empty-state">Không kết nối được Bridge.<br />Hãy chạy 1_Click_Setup.bat.</div>`;
    return;
  }

  const files = res.files || [];
  downloadsViewEl.innerHTML = "";
  const dirRow = document.createElement("div");
  dirRow.className = "sub-row";

  const dirLabel = document.createElement("div");
  dirLabel.className = "section-label";
  dirLabel.style.flex = "1";
  dirLabel.textContent = res.output_dir || "Thư mục đã tải";

  const cleanBtn = document.createElement("button");
  cleanBtn.className = "mini-btn";
  cleanBtn.textContent = "🧹 Dọn file dở / tạm";
  cleanBtn.title = "Xóa các file .downloading.mp4 và thư mục tạm còn sót";
  cleanBtn.addEventListener("click", async () => {
    const cRes = await chrome.runtime.sendMessage({ action: "CLEAN_TEMP" });
    if (cRes && cRes.ok) {
      showToast(cRes.message || "Đã dọn sạch file tạm!");
      renderDownloadsView();
    } else {
      showToast((cRes && cRes.error) || "Không dọn được file tạm", true);
    }
  });

  dirRow.appendChild(dirLabel);
  dirRow.appendChild(cleanBtn);
  downloadsViewEl.appendChild(dirRow);

  if (files.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.innerHTML = `Thư mục lưu đang trống:<br />${res.output_dir || ""}`;
    downloadsViewEl.appendChild(empty);
    return;
  }

  for (const f of files) {
    const card = document.createElement("div");
    card.className = "stream-card";

    const top = document.createElement("div");
    top.className = "card-top";

    const titleEl = document.createElement("div");
    titleEl.className = "stream-title";
    titleEl.textContent = f.name;

    const badges = document.createElement("div");
    badges.className = "badges";
    if (f.partial) {
      const pBadge = document.createElement("span");
      pBadge.className = "badge badge-aes";
      pBadge.textContent = "Đang dở";
      badges.appendChild(pBadge);
    }

    const sizeEl = document.createElement("span");
    sizeEl.className = "badge badge-dur";
    sizeEl.textContent = formatBytes(f.size) || "0 B";
    badges.appendChild(sizeEl);

    top.appendChild(titleEl);
    top.appendChild(badges);

    const controls = document.createElement("div");
    controls.className = "card-controls";

    const openBtn = document.createElement("button");
    openBtn.className = "btn-secondary";
    openBtn.textContent = "📂 Mở thư mục";
    openBtn.addEventListener("click", async () => {
      await chrome.runtime.sendMessage({ action: "OPEN_FOLDER" });
    });

    const delBtn = document.createElement("button");
    delBtn.className = "btn-danger";
    delBtn.textContent = "🗑️ Xóa file";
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

    controls.appendChild(openBtn);
    controls.appendChild(delBtn);

    card.appendChild(top);
    card.appendChild(controls);
    downloadsViewEl.appendChild(card);
  }
}

chooseFolderBtn.addEventListener("click", async () => {
  showToast("Đang mở hộp thoại chọn thư mục...");
  const res = await chrome.runtime.sendMessage({ action: "CHOOSE_FOLDER" });
  if (res && res.ok && res.output_dir) {
    savePathTextEl.textContent = res.output_dir;
    savePathTextEl.title = res.output_dir;
    showToast(`Đã đổi nơi lưu: ${res.output_dir}`);
    if (showingDownloads) renderDownloadsView();
  } else if (res && res.cancelled) {
    showToast("Đã giữ nguyên thư mục hiện tại.");
  } else {
    showToast((res && res.error) || "Không mở được hộp thoại chọn thư mục", true);
  }
});

autoOpenChk.addEventListener("change", async () => {
  const res = await chrome.runtime.sendMessage({
    action: "SET_SETTINGS",
    auto_open: autoOpenChk.checked
  });
  if (res && res.ok) {
    showToast(autoOpenChk.checked ? "Sẽ tự mở video khi tải xong" : "Đã tắt tự mở video");
  }
});

openGuiBtn.addEventListener("click", async () => {
  const res = await chrome.runtime.sendMessage({ action: "OPEN_GUI" });
  if (res && res.ok) {
    showToast(res.message || "Đã mở App Download!");
  } else {
    showToast((res && res.error) || "Không mở được App (hãy chạy 1_Click_Setup.bat)", true);
  }
});

openFolderBtn.addEventListener("click", async () => {
  const res = await chrome.runtime.sendMessage({ action: "OPEN_FOLDER" });
  if (res && res.ok) {
    showToast(res.message || "Đã mở thư mục lưu!");
  } else {
    showToast((res && res.error) || "Không mở được thư mục", true);
  }
});

downloadsTabBtn.addEventListener("click", () => {
  showingDownloads = !showingDownloads;
  if (showingDownloads) {
    downloadsTabBtn.classList.add("active");
    streamListEl.classList.add("hidden");
    downloadsViewEl.classList.remove("hidden");
    renderDownloadsView();
  } else {
    downloadsTabBtn.classList.remove("active");
    downloadsViewEl.classList.add("hidden");
    streamListEl.classList.remove("hidden");
  }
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

clearBtn.addEventListener("click", async () => {
  if (currentTabId === null) return;
  await chrome.runtime.sendMessage({
    action: "CLEAR_STREAMS",
    tabId: currentTabId
  });
  renderStreams([], []);
});

init();
