/* बिल बनवणे (cart) + बिल प्रिंट. सर्व रकमा सर्व्हरवर पुन्हा मोजल्या जातात. */
(function () {
  "use strict";
  var DEV = "०१२३४५६७८९";
  function norm(s) {
    return String(s == null ? "" : s).replace(/[०-९]/g, function (d) { return DEV.indexOf(d); }).replace(/,/g, "").trim();
  }
  function toPaise(s) {
    s = norm(s).replace("₹", "");
    if (!/^\d+(\.\d{1,2})?$/.test(s)) return null;
    var p = s.split(".");
    var v = parseInt(p[0], 10) * 100 + parseInt(((p[1] || "") + "00").slice(0, 2), 10);
    return v > 0 && v < 1e11 ? v : null;
  }
  function toMilli(s) {
    s = norm(s);
    if (!/^\d{1,6}(\.\d{1,3})?$/.test(s)) return null;
    var p = s.split(".");
    var v = parseInt(p[0], 10) * 1000 + parseInt(((p[1] || "") + "000").slice(0, 3), 10);
    return v > 0 && v <= 1e8 ? v : null;
  }
  function lineOf(price, qty) { return Math.floor((price * qty + 500) / 1000); }
  function inr(p) { return window.__fmtINR ? window.__fmtINR(p) : "₹" + (p / 100).toFixed(2); }
  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }
  function jget(url) {
    return fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } }).then(function (r) {
      return r.json().then(function (j) { return { status: r.status, body: j }; });
    });
  }

  // ---------------- बिल प्रिंट ----------------
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-paper]");
    if (!b) return;
    var paper = b.getAttribute("data-paper");
    document.body.setAttribute("data-paper", paper);
    var st = document.getElementById("pageSize");
    if (!st) { st = document.createElement("style"); st.id = "pageSize"; document.head.appendChild(st); }
    st.textContent = paper === "a4" ? "@page{size:A4;margin:12mm}"
      : "@page{size:" + (paper === "58" ? "58mm" : "80mm") + " auto;margin:2mm}";
    setTimeout(function () { window.print(); }, 50);
  });

  var form = document.getElementById("billForm");
  if (!form) return;

  // ---------------- cart ----------------
  var cartEl = document.getElementById("cart"), emptyEl = document.getElementById("cartEmpty"),
      totalEl = document.getElementById("cartTotal"), itemsField = document.getElementById("itemsField"),
      cidField = document.getElementById("cidField");
  var items = [], seq = 0;

  function addItem(it, focusQty) {
    // तोच बारकोड/वस्तू (आणि तोच पॅक) पुन्हा आला तर संख्या +1
    for (var i = 0; i < items.length; i++) {
      var o = items[i];
      var same = it.pid ? (o.pid === it.pid && (o.tier || null) === (it.tier || null))
                        : (it.barcode && o.barcode === it.barcode);
      if (same) {
        var q = toMilli(o.qty);
        if (q != null) o.qty = String((q + 1000) / 1000);
        render(o.key);
        return;
      }
    }
    items.push({ key: ++seq, name: it.name || "", barcode: it.barcode || "", price: it.price || "",
                 qty: it.qty || "1", pid: it.pid || null, tier: it.tier || null, unit: it.unit || "",
                 catPrice: it.catPrice || "", save: false });
    render(items[items.length - 1].key, focusQty ? "name" : null);
  }

  function recompute() {
    var total = 0;
    items.forEach(function (it) {
      var p = toPaise(it.price), q = toMilli(it.qty);
      it._line = p != null && q != null ? lineOf(p, q) : null;
      if (it._line != null) total += it._line;
    });
    totalEl.textContent = inr(total);
    emptyEl.hidden = items.length > 0;
    return total;
  }

  function refreshLines() {
    var tot = recompute();
    updateBar(tot);
    updateInvBadges();
    items.forEach(function (it) {
      var row = cartEl.querySelector('[data-key="' + it.key + '"]');
      if (!row) return;
      row.querySelector(".ci-line").textContent = it._line != null ? inr(it._line) : "—";
      var changed = it.pid && it.catPrice && toPaise(it.price) !== toPaise(it.catPrice) && toPaise(it.price) != null;
      row.querySelector(".ci-save").hidden = !changed;
      row.classList.toggle("bad", false);
    });
  }

  function render(flashKey, focus) {
    cartEl.textContent = "";
    items.forEach(function (it) {
      var row = el("div", "ci"); row.setAttribute("data-key", it.key);
      var top = el("div", "ci-top");
      var name = el("input", "ci-name"); name.type = "text"; name.value = it.name; name.maxLength = 100;
      name.placeholder = "वस्तूचे नाव"; name.setAttribute("data-f", "name");
      var rm = el("button", "icon-btn icon-danger ci-rm", "✕"); rm.type = "button"; rm.setAttribute("data-rm", it.key);
      rm.setAttribute("aria-label", "वस्तू काढा");
      top.appendChild(name); top.appendChild(rm);
      var mid = el("div", "ci-mid");
      var qty = el("div", "ci-qty");
      var minus = el("button", "qbtn", "−"); minus.type = "button"; minus.setAttribute("data-step", "-1");
      var qi = el("input"); qi.type = "text"; qi.inputMode = "decimal"; qi.value = it.qty; qi.setAttribute("data-f", "qty");
      qi.setAttribute("aria-label", "संख्या / वजन");
      var plus = el("button", "qbtn", "+"); plus.type = "button"; plus.setAttribute("data-step", "1");
      qty.appendChild(minus); qty.appendChild(qi); qty.appendChild(plus);
      var x = el("span", "ci-x", "×");
      var price = el("input", "ci-price"); price.type = "text"; price.inputMode = "decimal"; price.value = it.price;
      price.placeholder = "भाव ₹"; price.setAttribute("data-f", "price"); price.setAttribute("aria-label", "भाव");
      var line = el("b", "ci-line", "—");
      mid.appendChild(qty); mid.appendChild(x); mid.appendChild(price); mid.appendChild(line);
      row.appendChild(top); row.appendChild(mid);
      var note = [];
      if (it.unit) note.push("भाव प्रति " + it.unit);
      if (it.barcode) note.push("बारकोड " + it.barcode);
      if (note.length) row.appendChild(el("small", "muted ci-code", note.join(" · ")));
      var sv = el("label", "ci-save"); sv.hidden = true;
      var cb = el("input"); cb.type = "checkbox"; cb.setAttribute("data-f", "save"); cb.checked = !!it.save;
      sv.appendChild(cb); sv.appendChild(document.createTextNode(" हा नवीन भाव कायम करा (वस्तू यादीत)"));
      row.appendChild(sv);
      cartEl.appendChild(row);
      if (flashKey === it.key) {
        row.classList.add("pop");
        if (focus === "name") name.focus();
      }
    });
    refreshLines();
  }

  cartEl.addEventListener("input", function (e) {
    var f = e.target.getAttribute("data-f"), row = e.target.closest(".ci");
    if (!f || !row) return;
    var it = items.filter(function (x) { return String(x.key) === row.getAttribute("data-key"); })[0];
    if (!it) return;
    it[f] = f === "save" ? e.target.checked : e.target.value;
    refreshLines();
  });
  cartEl.addEventListener("click", function (e) {
    var rm = e.target.closest("[data-rm]"), st = e.target.closest("[data-step]");
    if (rm) {
      items = items.filter(function (x) { return String(x.key) !== rm.getAttribute("data-rm"); });
      render();
    } else if (st) {
      var row = st.closest(".ci");
      var it = items.filter(function (x) { return String(x.key) === row.getAttribute("data-key"); })[0];
      var q = toMilli(it.qty) || 1000;
      q = Math.max(1000 * 0 + 1, q + parseInt(st.getAttribute("data-step"), 10) * 1000);
      if (q > 1e8) q = 1e8;
      it.qty = String(q / 1000);
      row.querySelector('[data-f="qty"]').value = it.qty;
      refreshLines();
    }
  });

  // ---------------- वस्तू जोडणे ----------------
  var newBox = document.getElementById("newProd"), npCode = document.getElementById("npCode"),
      npName = document.getElementById("npName"), npPrice = document.getElementById("npPrice"),
      codeInput = document.getElementById("codeInput"), results = document.getElementById("prodResults"),
      search = document.getElementById("prodSearch");

  function fromProduct(p) {
    return { pid: p.id, name: p.name, barcode: p.barcode, price: p.price, catPrice: p.price,
             unit: p.unit && p.unit !== "नग" ? p.unit : "" };
  }

  // पॅक भाव असलेली वस्तू: आधी पर्याय निवडा (½ किलो ₹29 …), नाहीतर थेट जोडा
  function closeSheet() { var o = document.getElementById("tierSheet"); if (o) o.remove(); }
  function addProduct(p) {
    if (!p.tiers || !p.tiers.length) { addItem(fromProduct(p)); return; }
    closeSheet();
    var bg = el("div", "sheet-bg"); bg.id = "tierSheet";
    var sh = el("div", "sheet");
    sh.appendChild(el("h3", null, p.name));
    sh.appendChild(el("p", "muted", "किती घ्यायचे? (भाव प्रति " + (p.unit || "नग") + " ₹" + p.price + ")"));
    var grid = el("div", "sheet-grid");
    p.tiers.forEach(function (t) {
      var b = el("button", "sheet-opt"); b.type = "button";
      b.appendChild(el("b", null, t.label)); b.appendChild(el("span", null, "₹" + t.price));
      b.addEventListener("click", function () {
        closeSheet();
        addItem({ pid: p.id, tier: t.id, name: p.name + " – " + t.label, barcode: p.barcode, price: t.price, qty: "1", catPrice: "" });
      });
      grid.appendChild(b);
    });
    sh.appendChild(grid);
    var cu = el("button", "btn btn-soft sheet-custom", "दुसरे वजन/संख्या टाका (₹" + p.price + "/" + (p.unit || "नग") + ")");
    cu.type = "button";
    cu.addEventListener("click", function () { closeSheet(); addItem(fromProduct(p)); });
    sh.appendChild(cu);
    var cl = el("button", "btn btn-soft sheet-custom", "रद्द"); cl.type = "button"; cl.addEventListener("click", closeSheet);
    sh.appendChild(cl);
    bg.appendChild(sh);
    bg.addEventListener("click", function (e) { if (e.target === bg) closeSheet(); });
    document.body.appendChild(bg);
  }

  function lookup(code) {
    code = (code || "").trim();
    if (!code) return;
    jget("/api/product?code=" + encodeURIComponent(code)).then(function (r) {
      if (r.status === 401) { location.href = "/login"; return; }
      if (r.body && r.body.found) {
        newBox.hidden = true;
        addProduct(r.body.product);
        codeInput.value = "";
      } else {
        npCode.textContent = r.body.code || code;
        newBox.setAttribute("data-code", r.body.code || code);
        npName.value = ""; npPrice.value = "";
        newBox.hidden = false;
        npName.focus();
      }
    }).catch(function () { alert("नेटवर्क अडचण. पुन्हा प्रयत्न करा."); });
  }

  document.getElementById("scanBtn").addEventListener("click", function () {
    if (window.UdhariScan) window.UdhariScan.open(lookup);
  });
  codeInput.addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); lookup(codeInput.value); }
  });

  function newInline(save) {
    var name = npName.value.trim(), price = npPrice.value, code = newBox.getAttribute("data-code") || "";
    if (!name || toPaise(price) == null) { alert("वस्तूचे नाव आणि योग्य किंमत टाका."); return; }
    if (!save) {
      addItem({ name: name, barcode: code, price: norm(price) });
      newBox.hidden = true; codeInput.value = "";
      return;
    }
    var csrf = form.querySelector('[name="csrf_token"]').value;
    var body = new URLSearchParams({ csrf_token: csrf, name: name, barcode: code, price: norm(price) });
    fetch("/api/product", { method: "POST", credentials: "same-origin", body: body }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, body: j }; });
    }).then(function (r) {
      if (!r.ok) { alert((r.body && r.body.error) || "वस्तू साठवता आली नाही."); return; }
      addItem(fromProduct(r.body.product));
      newBox.hidden = true; codeInput.value = "";
    }).catch(function () { alert("नेटवर्क अडचण. पुन्हा प्रयत्न करा."); });
  }
  document.getElementById("npSave").addEventListener("click", function () { newInline(true); });
  document.getElementById("npOnce").addEventListener("click", function () { newInline(false); });
  document.getElementById("npCancel").addEventListener("click", function () { newBox.hidden = true; });
  document.getElementById("addBlank").addEventListener("click", function () { addItem({}, true); });

  // ---------------- वस्तू यादी (inventory) टॅब ----------------
  var invAll = null, invList = document.getElementById("invList"), invEmpty = document.getElementById("invEmpty"),
      invFilter = document.getElementById("invFilter"), cartBar = document.getElementById("cartBar");

  function qtyInCart(p) {
    var n = 0;
    items.forEach(function (it) { if (it.pid === p.id) { var q = toMilli(it.qty); n += q ? q / 1000 : 0; } });
    return n;
  }
  function updateBar(total) {
    if (!cartBar) return;
    cartBar.hidden = items.length === 0;
    document.getElementById("cbCount").textContent = String(items.length);
    document.getElementById("cbTotal").textContent = inr(total);
  }
  function updateInvBadges() {
    if (!invList) return;
    invList.querySelectorAll("li").forEach(function (li) {
      var pid = parseInt(li.getAttribute("data-pid"), 10), n = 0, rows = 0, hasTier = false;
      items.forEach(function (it) {
        if (it.pid === pid) { var q = toMilli(it.qty); n += q ? q / 1000 : 0; rows++; if (it.tier) hasTier = true; }
      });
      if (hasTier || rows > 1) n = rows;
      var badge = li.querySelector(".inv-in"), add = li.querySelector(".inv-add");
      badge.hidden = !n; add.hidden = !!n;
      badge.textContent = "×" + (Math.round(n * 1000) / 1000);
    });
  }
  function renderInv() {
    if (!invAll) return;
    var q = (invFilter.value || "").trim().toLowerCase();
    invList.textContent = "";
    var shown = 0;
    invAll.forEach(function (p) {
      if (q && p.name.toLowerCase().indexOf(q) < 0 && (p.barcode || "").toLowerCase().indexOf(q) < 0) return;
      shown++;
      var li = el("li"); li.setAttribute("data-pid", p.id); li.tabIndex = 0;
      var main = el("span", "inv-main"); main.appendChild(el("b", null, p.name));
      main.appendChild(el("small", null, p.barcode ? "बारकोड " + p.barcode : "बारकोड नाही"));
      if (p.tiers && p.tiers.length) main.appendChild(el("small", "inv-tiers", p.tiers.map(function (t) { return t.label + " ₹" + t.price; }).join(" · ")));
      var add = el("button", "inv-add", "+"); add.type = "button"; add.setAttribute("aria-label", "बिलात जोडा");
      li.appendChild(main); li.appendChild(el("span", "inv-price", "₹" + p.price + "/" + (p.unit || "नग")));
      li.appendChild(el("span", "inv-in")); li.appendChild(add);
      li.addEventListener("click", function () { addProduct(p); if (navigator.vibrate) navigator.vibrate(30); });
      li.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); li.click(); } });
      invList.appendChild(li);
    });
    invEmpty.hidden = shown > 0;
    updateInvBadges();
  }
  function loadInv() {
    if (invAll) return;
    jget("/api/products?all=1").then(function (r) {
      if (r.status === 401) { location.href = "/login"; return; }
      invAll = (r.body && r.body.items) || [];
      renderInv();
    }).catch(function () { invEmpty.textContent = "यादी लोड झाली नाही. पुन्हा प्रयत्न करा."; invEmpty.hidden = false; });
  }
  document.querySelectorAll(".seg-btn").forEach(function (b) {
    b.addEventListener("click", function () {
      var t = b.getAttribute("data-tab");
      document.querySelectorAll(".seg-btn").forEach(function (x) { x.classList.toggle("on", x === b); x.setAttribute("aria-selected", x === b); });
      document.getElementById("tabScan").hidden = t !== "scan";
      document.getElementById("tabInv").hidden = t !== "inv";
      if (t === "inv") loadInv();
    });
  });
  if (invFilter) invFilter.addEventListener("input", renderInv);
  var cbGo = document.getElementById("cbGo");
  if (cbGo) cbGo.addEventListener("click", function () { cartEl.scrollIntoView({ behavior: "smooth", block: "start" }); });

  var st;
  search.addEventListener("input", function () {
    clearTimeout(st);
    var q = search.value.trim();
    if (!q) { results.hidden = true; return; }
    st = setTimeout(function () {
      jget("/api/products?q=" + encodeURIComponent(q)).then(function (r) {
        results.textContent = "";
        var list = (r.body && r.body.items) || [];
        if (!list.length) {
          var li = el("li", "muted", "सापडले नाही – “सुटी वस्तू” जोडा"); results.appendChild(li);
        }
        list.forEach(function (p) {
          var li = el("li"); li.tabIndex = 0;
          li.appendChild(el("b", null, p.name)); li.appendChild(el("span", null, "₹" + p.price));
          li.addEventListener("click", function () { addProduct(p); search.value = ""; results.hidden = true; });
          results.appendChild(li);
        });
        results.hidden = false;
      });
    }, 180);
  });
  document.addEventListener("click", function (e) { if (!e.target.closest("#prodSearch, #prodResults")) results.hidden = true; });

  // ---------------- ग्राहक निवड ----------------
  var pick = document.getElementById("custPick");
  if (pick) {
    var sync = function () {
      var opts = document.querySelectorAll("#custList option"), id = "";
      for (var i = 0; i < opts.length; i++) if (opts[i].value === pick.value) { id = opts[i].getAttribute("data-id"); break; }
      cidField.value = id;
    };
    pick.addEventListener("input", sync); pick.addEventListener("change", sync);
  }

  // ---------------- जतन ----------------
  form.addEventListener("submit", function (e) {
    var bad = false;
    if (!cidField.value) { alert("ग्राहक निवडा (यादीतून)."); e.preventDefault(); return; }
    if (!items.length) { alert("बिलात किमान एक वस्तू जोडा."); e.preventDefault(); return; }
    items.forEach(function (it) {
      var row = cartEl.querySelector('[data-key="' + it.key + '"]');
      var ok = it.name.trim() && toPaise(it.price) != null && toMilli(it.qty) != null;
      if (row) row.classList.toggle("bad", !ok);
      if (!ok) bad = true;
    });
    if (bad) { alert("लाल रंगातील वस्तूंचे नाव/भाव/संख्या तपासा."); e.preventDefault(); return; }
    itemsField.value = JSON.stringify(items.map(function (it) {
      return { name: it.name, barcode: it.barcode, price: norm(it.price), qty: norm(it.qty), unit: it.unit || "", pid: it.pid, tier: it.tier, save_price: !!it.save };
    }));
  }, true);

  // चूक होऊन परत आले तर cart परत भरा
  try {
    var init = JSON.parse(window.__CART__ || "[]");
    init.forEach(function (x) { addItem({ name: x.name, barcode: x.barcode, price: x.price, qty: x.qty, pid: x.pid, tier: x.tier, unit: x.unit }); });
  } catch (e) { /* ignore */ }
  render();
})();
