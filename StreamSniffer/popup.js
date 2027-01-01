const streamListEl = document.getElementById("streamList");
const downloadsViewEl = document.getElementById("downloadsView");
const hostStatusEl = document.getElementById("hostStatus");
const openFolderBtn = document.getElementById("openFolderBtn");
const downloadsTabBtn = document.getElementById("downloadsTabBtn");
const clearBtn = document.getElementById("clearBtn");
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
  if (!bytes || bytes <= 0) return "0 B";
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
    return `ffmpeg -headers "${headerLines}\\r\\n" -i "${url}" -c copy "${safeName}.mp4"`;
  }
  return `ffmpeg -i "${url}" -c copy "${safeName}.mp4"`;
}

async function checkNativeHost() {
  const res = await chrome.runtime.sendMessage({ action: "CHECK_NATIVE_HOST" });
  if (res && res.ok) {
    hostStatusEl.textContent = "Bridge OK";
    hostStatusEl.className = "status-pill status-ok";
    hostStatusEl.title = `Kết nối thành công${res.iload_found ? " (iLoad OK)" : ""}`;
  } else {
    hostStatusEl.textContent = "Chưa cài Bridge";
    hostStatusEl.className = "status-pill status-err";
    hostStatusEl.title = (res && res.error) || "Chưa cài đặt Native Host trên Windows";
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

    if (stream.hasEncryption) {
      const aesBadge = document.createElement("span");
      aesBadge.className = "badge badge-aes";
      aesBadge.textContent = "AES-128";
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
      for (const v of stream.variants) {
        const opt = document.createElement("option");
        opt.value = v.url;
        opt.textContent = v.resolution ? `${v.label} (${v.resolution})` : v.label;
        qualitySelect.appendChild(opt);
      }
      controls.appendChild(qualitySelect);
    }

    const getSelectedUrl = () =>
      qualitySelect ? qualitySelect.value : stream.url;

    const getSelectedLabel = () => {
      if (!qualitySelect) return "";
      const opt = qualitySelect.options[qualitySelect.selectedIndex];
      return opt ? opt.textContent.split(" ")[0] : "";
    };

    const getSelectedSubtitles = () => {
      if (!subSelect) return [];
      const idx = parseInt(subSelect.value, 10);
      if (isNaN(idx) || idx < 0 || !sortedSubs[idx]) return [];
      return [sortedSubs[idx]];
    };

    const downloadBtn = document.createElement("button");
    downloadBtn.className = "btn-primary";
    downloadBtn.textContent = sortedSubs.length > 0 ? "⬇ Download + Sub" : "⬇ Download";
    downloadBtn.addEventListener("click", async () => {
      const targetUrl = getSelectedUrl();
      const qLabel = getSelectedLabel();
      const finalName = qLabel ? `${stream.title}_${qLabel}` : stream.title;
      const chosenSubs = getSelectedSubtitles();
      const res = await chrome.runtime.sendMessage({
        action: "DOWNLOAD_STREAM",
        mode: "auto",
        url: targetUrl,
        filename: finalName,
        streamType: stream.streamType,
        headers: stream.headers || {},
        subtitles: chosenSubs
      });
      if (res && res.ok) {
        showToast(res.message || "Đã bắt đầu tải tốc độ cao!");
      } else {
        showToast(
          `Lỗi Bridge: ${(res && res.error) || "Hãy chạy 1_Click_Setup.bat"}`,
          true
        );
      }
    });

    const iloadBtn = document.createElement("button");
    iloadBtn.className = "btn-secondary";
    iloadBtn.textContent = "iLoad";
    iloadBtn.title = "Gửi sang C:\\Program Files\\iLoad (HTTP qua proxy kèm Headers; M3U8 tự chuyển HLS 24x)";
    iloadBtn.addEventListener("click", async () => {
      const targetUrl = getSelectedUrl();
      const qLabel = getSelectedLabel();
      const finalName = qLabel ? `${stream.title}_${qLabel}` : stream.title;
      const chosenSubs = getSelectedSubtitles();
      const res = await chrome.runtime.sendMessage({
        action: "DOWNLOAD_STREAM",
        mode: "iload",
        url: targetUrl,
        filename: finalName,
        streamType: stream.streamType,
        headers: stream.headers || {},
        subtitles: chosenSubs
      });
      if (res && res.ok) {
        showToast(res.message || "Đã gửi URL sang iLoad!");
      } else {
        showToast((res && res.error) || "Không gọi được iLoad", true);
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
    controls.appendChild(iloadBtn);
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
  if (files.length === 0) {
    downloadsViewEl.innerHTML = `<div class="empty-state">Thư mục lưu đang trống:<br />${res.output_dir || ""}</div>`;
    return;
  }

  downloadsViewEl.innerHTML = "";
  const dirLabel = document.createElement("div");
  dirLabel.className = "section-label";
  dirLabel.textContent = res.output_dir || "Thư mục đã tải";
  downloadsViewEl.appendChild(dirLabel);

  for (const f of files) {
    const card = document.createElement("div");
    card.className = "stream-card";

    const top = document.createElement("div");
    top.className = "card-top";

    const titleEl = document.createElement("div");
    titleEl.className = "stream-title";
    titleEl.textContent = f.name;

    const sizeEl = document.createElement("span");
    sizeEl.className = "badge badge-dur";
    sizeEl.textContent = formatBytes(f.size);

    top.appendChild(titleEl);
    top.appendChild(sizeEl);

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
