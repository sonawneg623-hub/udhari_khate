/* दुकान सेटिंग्ज: लोगो लहान करणे + बिल नमुना live */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var form = $("shopForm");
  if (!form) return;

  function bind(inp, out, wrap) {
    var i = $(inp), o = $(out);
    if (!i || !o) return;
    function up() {
      var v = i.value.trim();
      (o.querySelector("span") || o).textContent = v;
      if (wrap) o.hidden = !v;
    }
    i.addEventListener("input", up);
  }
  var name = $("shName");
  name.addEventListener("input", function () { $("pvName").textContent = name.value.trim() || "दुकानाचे नाव"; });
  bind("shTag", "pvTag", true); bind("shAddr", "pvAddr", true); bind("shPhone", "pvPhone", true);
  $("shPrefix").addEventListener("input", function () { $("pvNo").textContent = $("shPrefix").value.trim(); });
  $("shFoot").addEventListener("input", function () { $("pvFoot").textContent = $("shFoot").value.trim() || "धन्यवाद, पुन्हा भेट द्या 🙏"; });

  var inp = $("logoIn"), note = $("logoNote"), box = $("logoBox"), pv = $("pvLogo");
  function showLogo(url) {
    box.textContent = "";
    var im = document.createElement("img"); im.src = url; im.alt = "लोगो"; box.appendChild(im);
    pv.src = url; pv.hidden = false;
  }
  $("logoPick").addEventListener("click", function () { inp.click(); });
  var rm = $("logoRemove");
  if (rm) rm.addEventListener("click", function () {
    $("removeLogo").value = "1"; inp.value = "";
    box.innerHTML = '<span class="muted">लोगो नाही</span>'; pv.hidden = true; pv.removeAttribute("src");
    note.textContent = "जतन केल्यावर लोगो काढला जाईल.";
  });

  inp.addEventListener("change", function () {
    var f = inp.files && inp.files[0];
    if (!f) return;
    if (!/^image\/(png|jpeg|webp)$/.test(f.type)) { note.textContent = "⚠ फक्त PNG, JPG किंवा WEBP निवडा."; inp.value = ""; return; }
    var url = URL.createObjectURL(f), im = new Image();
    im.onload = function () {
      var max = 400, sc = Math.min(1, max / Math.max(im.width, im.height));
      var w = Math.max(1, Math.round(im.width * sc)), h = Math.max(1, Math.round(im.height * sc));
      var cv = document.createElement("canvas"); cv.width = w; cv.height = h;
      var cx = cv.getContext("2d");
      function out(type, q, bg) {
        if (bg) { cx.fillStyle = "#fff"; cx.fillRect(0, 0, w, h); } else cx.clearRect(0, 0, w, h);
        cx.drawImage(im, 0, 0, w, h);
        return new Promise(function (res) { cv.toBlob(res, type, q); });
      }
      var first = f.type === "image/png" ? out("image/png") : out("image/jpeg", 0.9, true);
      first.then(function (b) {
        if (b && b.size > 300000) return out("image/jpeg", 0.85, true);   // मोठा PNG -> JPEG
        return b;
      }).then(function (b) {
        URL.revokeObjectURL(url);
        if (!b) { note.textContent = "⚠ लोगो वाचता आला नाही."; return; }
        var file = new File([b], b.type === "image/png" ? "logo.png" : "logo.jpg", { type: b.type });
        var dt = new DataTransfer(); dt.items.add(file); inp.files = dt.files;
        $("removeLogo").value = "";
        showLogo(URL.createObjectURL(b));
        note.textContent = "लोगो तयार (" + Math.round(b.size / 1024) + " KB) – जतन करा दाबा.";
      });
    };
    im.onerror = function () { URL.revokeObjectURL(url); note.textContent = "⚠ हा फोटो उघडता आला नाही."; inp.value = ""; };
    im.src = url;
  });
})();
