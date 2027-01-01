const streamListEl = document.getElementById("streamList");
const hostStatusEl = document.getElementById("hostStatus");
const clearBtn = document.getElementById("clearBtn");
const toastEl = document.getElementById("toast");

let currentTabId = null;

function showToast(message, isError = false) {
  toastEl.textContent = message;
  toastEl.className = isError ? "toast error" : "toast";
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => {
    toastEl.className = "toast hidden";
  }, 4500);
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

function renderStreams(streams) {
  if (!streams || streams.length === 0) {
    streamListEl.innerHTML = `
      <div class="empty-state">
        Chưa bắt được stream nào ở tab này.<br />
        Hãy bấm Play video trên trang web rồi mở lại.
      </div>`;
    return;
  }

  streamListEl.innerHTML = "";
  for (const stream of streams) {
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

    const titleEl = document.createElement("div");
    titleEl.className = "stream-title";
    titleEl.textContent = stream.title || "video";

    top.appendChild(titleEl);
    top.appendChild(badges);

    const urlEl = document.createElement("div");
    urlEl.className = "stream-url";
    urlEl.textContent = stream.url;
    urlEl.title = stream.url;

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

    const downloadBtn = document.createElement("button");
    downloadBtn.className = "btn-primary";
    downloadBtn.textContent = "⬇ Download";
    downloadBtn.addEventListener("click", async () => {
      const targetUrl = getSelectedUrl();
      const qLabel = getSelectedLabel();
      const finalName = qLabel ? `${stream.title}_${qLabel}` : stream.title;
      const res = await chrome.runtime.sendMessage({
        action: "DOWNLOAD_STREAM",
        mode: "auto",
        url: targetUrl,
        filename: finalName,
        streamType: stream.streamType,
        headers: stream.headers || {}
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
    iloadBtn.title = "Gửi thẳng sang C:\\Program Files\\iLoad";
    iloadBtn.addEventListener("click", async () => {
      const targetUrl = getSelectedUrl();
      const qLabel = getSelectedLabel();
      const finalName = qLabel ? `${stream.title}_${qLabel}` : stream.title;
      const res = await chrome.runtime.sendMessage({
        action: "DOWNLOAD_STREAM",
        mode: "iload",
        url: targetUrl,
        filename: finalName,
        streamType: stream.streamType,
        headers: stream.headers || {}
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
    card.appendChild(controls);
    streamListEl.appendChild(card);
  }
}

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
    renderStreams(res.streams);
  }
}

clearBtn.addEventListener("click", async () => {
  if (currentTabId === null) return;
  await chrome.runtime.sendMessage({
    action: "CLEAR_STREAMS",
    tabId: currentTabId
  });
  renderStreams([]);
});

init();
