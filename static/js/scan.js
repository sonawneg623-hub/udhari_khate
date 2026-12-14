/* बारकोड स्कॅनर: मोबाईल कॅमेरा.
   Chrome/Android मध्ये BarcodeDetector (वेगवान); नसेल तर ZXing (static/js/vendor/zxing.min.js) लोड होते. */
(function () {
  "use strict";
  var ZX_SRC = (document.currentScript && document.currentScript.src || "").replace(/scan\.js.*$/, "vendor/zxing.min.js");
  var ov, video, statusEl, stream, timer, busy = false, onCode = null, detector = null, zx = null, canvas, ctx2d;

  function toast(msg) {
    var box = document.querySelector(".flashes");
    if (!box) {
      box = document.createElement("div");
      box.className = "flashes";
      var page = document.querySelector("main.page");
      if (page) page.insertBefore(box, page.firstChild);
    }
    var d = document.createElement("div");
    d.className = "flash flash-error";
    d.textContent = msg;
    box.appendChild(d);
    setTimeout(function () { d.remove(); }, 6000);
  }

  function build() {
    if (ov) return;
    ov = document.createElement("div");
    ov.className = "scan-ov";
    ov.hidden = true;
    ov.setAttribute("role", "dialog");
    ov.setAttribute("aria-label", "बारकोड स्कॅन");
    ov.innerHTML =
      '<video class="scan-video" playsinline muted></video>' +
      '<div class="scan-frame"><i></i></div>' +
      '<p class="scan-status" role="status"></p>' +
      '<button type="button" class="scan-close">बंद करा</button>';
    document.body.appendChild(ov);
    video = ov.querySelector("video");
    statusEl = ov.querySelector(".scan-status");
    ov.querySelector(".scan-close").addEventListener("click", close);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !ov.hidden) close(); });
  }

  function loadZX() {
    return new Promise(function (res, rej) {
      if (window.ZXing) return res(window.ZXing);
      var s = document.createElement("script");
      s.src = ZX_SRC;
      s.onload = function () { res(window.ZXing); };
      s.onerror = function () { rej(new Error("zxing")); };
      document.head.appendChild(s);
    });
  }

  function stop() {
    clearTimeout(timer);
    timer = null;
    if (stream) { stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }
    if (video) { video.pause(); video.srcObject = null; }
  }

  function close() {
    stop();
    busy = false;
    if (ov) ov.hidden = true;
    document.documentElement.classList.remove("scan-open");
  }

  function found(code) {
    if (navigator.vibrate) navigator.vibrate(60);
    var cb = onCode;
    close();
    if (cb) cb(String(code).trim());
  }

  function loop() {
    if (!stream) return;
    var next = function () { timer = setTimeout(loop, 140); };
    if (video.readyState < 2) return next();
    if (detector) {
      detector.detect(video).then(function (codes) {
        if (codes && codes.length && codes[0].rawValue) found(codes[0].rawValue); else next();
      }).catch(next);
    } else if (zx) {
      try {
        var w = video.videoWidth, h = video.videoHeight;
        if (!w) return next();
        canvas = canvas || document.createElement("canvas");
        // मध्य भाग (बारकोडचा पट्टा) मोठा करून वाचतो – जलद आणि अचूक
        var cw = Math.min(w, 960), ch = Math.round(cw * h / w);
        canvas.width = cw; canvas.height = ch;
        ctx2d = canvas.getContext("2d", { willReadFrequently: true });
        ctx2d.drawImage(video, 0, 0, cw, ch);
        var src = new zx.HTMLCanvasElementLuminanceSource(canvas);
        var bmp = new zx.BinaryBitmap(new zx.HybridBinarizer(src));
        var r = zx.reader.decode(bmp);
        if (r && r.getText()) return found(r.getText());
      } catch (e) { /* NotFoundException = अजून बारकोड नाही */ }
      next();
    }
  }

  async function open(cb) {
    build();
    onCode = cb;
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toast("कॅमेरा फक्त सुरक्षित (https) साइटवर चालतो. बारकोड हाताने टाका.");
      return;
    }
    ov.hidden = false;
    document.documentElement.classList.add("scan-open");
    statusEl.textContent = "कॅमेरा सुरू होत आहे…";
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
    } catch (err) {
      close();
      toast(err && err.name === "NotAllowedError"
        ? "कॅमेरा परवानगी द्या (ब्राउझर सेटिंग → साइट परवानग्या → कॅमेरा) किंवा बारकोड हाताने टाका."
        : "कॅमेरा सुरू झाला नाही. बारकोड हाताने टाका.");
      return;
    }
    video.srcObject = stream;
    try { await video.play(); } catch (e) { /* autoplay */ }
    detector = null; zx = null;
    if ("BarcodeDetector" in window) {
      try {
        var fm = ["ean_13", "ean_8", "upc_a", "upc_e", "code_128", "code_39", "itf", "qr_code"];
        var sup = await BarcodeDetector.getSupportedFormats();
        fm = fm.filter(function (f) { return sup.indexOf(f) >= 0; });
        if (fm.length) detector = new BarcodeDetector({ formats: fm });
      } catch (e) { detector = null; }
    }
    if (!detector) {
      try {
        var Z = await loadZX();
        var hints = new Map();
        hints.set(Z.DecodeHintType.POSSIBLE_FORMATS, [Z.BarcodeFormat.EAN_13, Z.BarcodeFormat.EAN_8,
          Z.BarcodeFormat.UPC_A, Z.BarcodeFormat.UPC_E, Z.BarcodeFormat.CODE_128, Z.BarcodeFormat.CODE_39,
          Z.BarcodeFormat.ITF, Z.BarcodeFormat.QR_CODE]);
        hints.set(Z.DecodeHintType.TRY_HARDER, true);
        var reader = new Z.MultiFormatReader();
        reader.setHints(hints);
        zx = { reader: reader, HTMLCanvasElementLuminanceSource: Z.HTMLCanvasElementLuminanceSource,
               BinaryBitmap: Z.BinaryBitmap, HybridBinarizer: Z.HybridBinarizer };
      } catch (e) {
        close();
        toast("स्कॅनर लोड झाला नाही. बारकोड हाताने टाका.");
        return;
      }
    }
    statusEl.textContent = "बारकोड चौकटीत ठेवा";
    loop();
  }

  window.UdhariScan = { open: open, close: close };

  // data-scan-for-field="name": त्या नावाच्या input मध्ये स्कॅन केलेला कोड भरतो
  document.addEventListener("click", function (e) {
    var btn = e.target.closest && e.target.closest("[data-scan-for-field]");
    if (!btn) return;
    var form = btn.closest("form") || document;
    var input = form.querySelector('[name="' + btn.getAttribute("data-scan-for-field") + '"]');
    if (!input) return;
    open(function (code) {
      input.value = code;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      if (btn.hasAttribute("data-scan-submit") && input.form) {
        if (input.form.requestSubmit) input.form.requestSubmit(); else input.form.submit();
      }
    });
  });
})();
