(() => {
  if (window.__streamSnifferHooked) return;
  window.__streamSnifferHooked = true;

  const notify = (url, bodyText) => {
    try {
      if (!url || typeof url !== "string") return;
      if (typeof bodyText !== "string") return;
      const trimmed = bodyText.trimStart();
      const isM3U8 = trimmed.startsWith("#EXTM3U");
      const isVTT = trimmed.startsWith("WEBVTT");
      if (!isM3U8 && !isVTT) return;

      window.postMessage(
        {
          __streamSniffer: true,
          type: isM3U8 ? "M3U8_SNIFFED" : "SUBTITLE_SNIFFED",
          url: new URL(url, window.location.href).href,
          playlistText: isM3U8 ? bodyText.slice(0, 2000000) : "",
          pageUrl: window.location.href,
          pageTitle: document.title || ""
        },
        "*"
      );
    } catch (_) {
      // Ignore cross-origin or URL parse errors
    }
  };

  // Hook fetch()
  const origFetch = window.fetch;
  if (typeof origFetch === "function") {
    window.fetch = async function (...args) {
      const response = await origFetch.apply(this, args);
      try {
        const reqUrl =
          typeof args[0] === "string"
            ? args[0]
            : args[0] && args[0].url
            ? args[0].url
            : response.url;

        const ct = (response.headers.get("content-type") || "").toLowerCase();
        const looksTextOrPlaylist =
          !ct ||
          ct.includes("mpegurl") ||
          ct.includes("text") ||
          ct.includes("octet-stream") ||
          ct.includes("json") ||
          reqUrl.includes(".m3u8") ||
          reqUrl.includes("m3u");

        if (looksTextOrPlaylist && response.ok) {
          const clone = response.clone();
          clone
            .text()
            .then((text) => {
              const t = text ? text.trimStart() : "";
              if (t.startsWith("#EXTM3U") || t.startsWith("WEBVTT")) {
                notify(response.url || reqUrl, text);
              }
            })
            .catch(() => {});
        }
      } catch (_) {}
      return response;
    };
  }

  // Hook XMLHttpRequest
  const origOpen = XMLHttpRequest.prototype.open;
  const origSend = XMLHttpRequest.prototype.send;

  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    this.__ssUrl = url;
    return origOpen.call(this, method, url, ...rest);
  };

  XMLHttpRequest.prototype.send = function (...args) {
    this.addEventListener("load", function () {
      try {
        if (this.responseType === "" || this.responseType === "text") {
          const text = this.responseText;
          const t = text ? text.trimStart() : "";
          if (t.startsWith("#EXTM3U") || t.startsWith("WEBVTT")) {
            notify(this.responseURL || this.__ssUrl, text);
          }
        }
      } catch (_) {}
    });
    return origSend.apply(this, args);
  };
})();
