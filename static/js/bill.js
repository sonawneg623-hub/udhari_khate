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

  function addItem(it, focusQty, noMerge) {
    // तोच बारकोड/वस्तू (आणि तोच पॅक) पुन्हा आला तर संख्या +1
    for (var i = 0; !noMerge && i < items.length; i++) {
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
      document.getElementById("tabList").hidden = t !== "list";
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


  // ---------------- फोटो / टाईप केलेली यादी -> तपासणी -> बिल ----------------
  var lrRows = document.getElementById("lrRows"), listReview = document.getElementById("listReview"),
      listStatus = document.getElementById("listStatus"), lrSummary = document.getElementById("lrSummary"),
      listText = document.getElementById("listText");
  var lr = [];            // तपासणी ओळी

  function fmtNum(n) { return String(Math.round(n * 1000) / 1000); }
  var SAME = { "किलो": "लिटर", "लिटर": "किलो", "नग": "पॅकेट", "पॅकेट": "नग" };
  function convQty(r, p) {
    var q = r.qty_milli == null ? 1000 : r.qty_milli, u = r.unit, pu = p ? (p.unit || "नग") : null;
    if (!p || !u || u === pu || SAME[u] === pu) return { qty: fmtNum(q / 1000), warn: "" };
    if (u === "ग्रॅम" && pu === "किलो") return { qty: fmtNum(q / 1e6), warn: "" };
    if (u === "मिली" && pu === "लिटर") return { qty: fmtNum(q / 1e6), warn: "" };
    return { qty: fmtNum(q / 1000), warn: "मागणी " + fmtNum(q / 1000) + " " + u + " – वस्तूचे एकक " + pu + ". संख्या तपासा." };
  }
  function setProduct(r, p) {
    r.product = p;
    var c = convQty(r, p);
    r.qty = c.qty; r.warn = c.warn;
  }
  function reqText(r) {
    return r.name + (r.qty_milli != null ? " · " + fmtNum(r.qty_milli / 1000) + (r.unit ? " " + r.unit : "") : "");
  }
  function lineTotalText(r) {
    var p = toPaise(r.product ? r.product.price : r.custPrice), q = toMilli(r.qty);
    return p != null && q != null ? inr(lineOf(p, q)) : "—";
  }

  function attachSearch(input, ul, onPick, exclude) {
    var t;
    input.addEventListener("input", function () {
      clearTimeout(t);
      var q = input.value.trim();
      if (!q) { ul.hidden = true; return; }
      t = setTimeout(function () {
        jget("/api/products?q=" + encodeURIComponent(q)).then(function (res) {
          ul.textContent = "";
          var list = ((res.body && res.body.items) || []).filter(function (p) { return !exclude || exclude() !== p.id; });
          if (!list.length) ul.appendChild(el("li", "muted", "सापडले नाही"));
          list.forEach(function (p) {
            var li = el("li"); li.tabIndex = 0;
            li.appendChild(el("b", null, p.name)); li.appendChild(el("span", null, "₹" + p.price + "/" + (p.unit || "नग")));
            li.addEventListener("click", function () { ul.hidden = true; input.value = ""; onPick(p); });
            ul.appendChild(li);
          });
          ul.hidden = false;
        });
      }, 180);
    });
  }

  function altQueryFor(p) {
    var base = p.name.replace(/\(.*?\)/g, "").trim().split(/\s+/);
    var w = base[base.length - 1];
    return w.length >= 2 ? w : base[0];
  }

  function renderLR() {
    lrRows.textContent = "";
    var okCount = 0, skip = 0;
    lr.forEach(function (r, idx) {
      if (r.status === "skip") skip++; else okCount++;
      var card = el("div", "lr lr-" + r.status);
      card.setAttribute("data-i", idx);
      var top = el("div", "lr-top");
      top.appendChild(el("small", "muted", "वाचले: " + r.raw));
      var sk = el("button", "icon-btn", r.status === "skip" ? "↩︎" : "✕"); sk.type = "button";
      sk.setAttribute("aria-label", r.status === "skip" ? "परत घ्या" : "वगळा");
      sk.addEventListener("click", function () { r.status = r.status === "skip" ? "ok" : "skip"; renderLR(); });
      top.appendChild(sk); card.appendChild(top);
      if (r.status === "skip") { card.appendChild(el("p", "muted lr-skipped", "वगळले: " + reqText(r))); lrRows.appendChild(card); return; }

      if (r.status === "alt") {
        card.appendChild(el("p", "lr-altnote", "उपलब्ध नाही: " + (r.reqProduct ? r.reqProduct.name : reqText(r)) + " → पर्यायी वस्तू द्या"));
      }
      var pr = el("div", "lr-prod");
      if (r.product) {
        pr.appendChild(el("b", null, r.product.name));
        pr.appendChild(el("small", "muted", " ₹" + r.product.price + "/" + (r.product.unit || "नग")));
      } else {
        pr.appendChild(el("span", "lr-nomatch", r.status === "alt" ? "पर्यायी वस्तू निवडा ↓" : "जुळणारी वस्तू निवडा ↓ (किंवा खाली नाव/भाव टाका)"));
      }
      card.appendChild(pr);

      // जलद पर्याय (chips)
      var chips = el("div", "lr-chips");
      var seen = {};
      var pool = (r.status === "alt" ? (r.altCands || []) : r.cands) || [];
      pool.forEach(function (cp) {
        if (seen[cp.id] || (r.product && r.product.id === cp.id) || (r.status === "alt" && r.reqProduct && r.reqProduct.id === cp.id)) return;
        seen[cp.id] = 1;
        var b = el("button", "chip-btn", cp.name); b.type = "button";
        b.addEventListener("click", function () { setProduct(r, cp); renderLR(); });
        chips.appendChild(b);
      });
      if (chips.children.length) card.appendChild(chips);

      var sw = el("div", "lr-search");
      var si = el("input"); si.type = "search"; si.placeholder = r.status === "alt" ? "पर्यायी वस्तू शोधा" : "दुसरी वस्तू शोधा"; si.autocomplete = "off";
      var ul = el("ul", "suggest"); ul.hidden = true;
      attachSearch(si, ul, function (p) { setProduct(r, p); renderLR(); }, function () { return r.reqProduct && r.status === "alt" ? r.reqProduct.id : -1; });
      sw.appendChild(si); sw.appendChild(ul); card.appendChild(sw);

      if (!r.product) {
        var cu = el("div", "date-pair lr-custom");
        var cn = el("input"); cn.type = "text"; cn.maxLength = 100; cn.placeholder = "वस्तूचे नाव"; cn.value = r.custName || ""; cn.setAttribute("data-f", "cn");
        var cp = el("input"); cp.type = "text"; cp.inputMode = "decimal"; cp.placeholder = "भाव ₹ (प्रति एकक)"; cp.value = r.custPrice || ""; cp.setAttribute("data-f", "cp");
        cn.addEventListener("input", function () { r.custName = cn.value; });
        cp.addEventListener("input", function () { r.custPrice = cp.value; var t2 = card.querySelector(".lr-line"); if (t2) t2.textContent = lineTotalText(r); });
        cu.appendChild(cn); cu.appendChild(cp); card.appendChild(cu);
      }

      var qrow = el("div", "lr-qty");
      var qi = el("input"); qi.type = "text"; qi.inputMode = "decimal"; qi.value = r.qty; qi.setAttribute("aria-label", "संख्या / वजन");
      qi.addEventListener("input", function () { r.qty = qi.value; card.querySelector(".lr-line").textContent = lineTotalText(r); });
      qrow.appendChild(qi);
      qrow.appendChild(el("span", "muted", r.product ? (r.product.unit || "नग") : "एकक"));
      qrow.appendChild(el("b", "lr-line", lineTotalText(r)));
      card.appendChild(qrow);
      if (r.warn) card.appendChild(el("small", "lr-warn", "⚠ " + r.warn));

      var st = el("div", "lr-st");
      var okb = el("button", "seg-btn" + (r.status === "ok" ? " on" : ""), "✓ मिळाले"); okb.type = "button";
      okb.addEventListener("click", function () {
        if (r.status === "ok") return;
        r.status = "ok"; setProduct(r, r.reqProduct || r.firstBest || null); renderLR();
      });
      var nab = el("button", "seg-btn" + (r.status === "alt" ? " on" : ""), "✗ उपलब्ध नाही → पर्यायी"); nab.type = "button";
      nab.addEventListener("click", function () {
        if (r.status === "alt") return;
        r.reqProduct = r.product || r.reqProduct || null;
        r.status = "alt"; r.product = null; r.custName = ""; r.custPrice = ""; r.altCands = [];
        renderLR();
        var q = r.reqProduct ? altQueryFor(r.reqProduct) : (r.name.split(/\s+/).pop() || "");
        if (q) jget("/api/products?q=" + encodeURIComponent(q)).then(function (res) {
          r.altCands = ((res.body && res.body.items) || []).filter(function (x) { return !r.reqProduct || x.id !== r.reqProduct.id; }).slice(0, 8);
          if (r.status === "alt" && !r.product) renderLR();
        });
      });
      st.appendChild(okb); st.appendChild(nab); card.appendChild(st);
      lrRows.appendChild(card);
    });
    lrSummary.textContent = okCount + " वस्तू बिलात जातील" + (skip ? " · " + skip + " वगळल्या" : "") + ". जोडल्यानंतर खाली बिलात भाव/संख्या बदलता येतात.";
  }

  function showReview(rows) {
    lr = rows.map(function (x) {
      var best = null;
      x.cands.forEach(function (cp) { if (cp.id === x.best) best = cp; });
      var r = { raw: x.raw, name: x.name, qty_milli: x.qty_milli, unit: x.unit, cands: x.cands, status: "ok",
                product: null, reqProduct: null, qty: "1", warn: "", custName: x.name, custPrice: "", altCands: [] };
      r.firstBest = best;
      setProduct(r, best);
      r.reqProduct = best;
      return r;
    });
    listReview.hidden = false;
    renderLR();
    listReview.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function parseList(fd) {
    listStatus.textContent = "यादी वाचत आहे… (फोटोसाठी १०–२० सेकंद लागू शकतात)";
    fd.append("csrf_token", form.querySelector('[name="csrf_token"]').value);
    fetch("/api/list/parse", { method: "POST", credentials: "same-origin", body: fd })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, status: r.status, body: j }; }); })
      .then(function (r) {
        if (r.status === 401) { location.href = "/login"; return; }
        if (!r.ok) {
          listStatus.textContent = "⚠ " + ((r.body && r.body.error) || "यादी वाचता आली नाही.");
          if (r.body && r.body.ocr_off) { var d = document.querySelector(".list-type"); if (d) d.open = true; }
          return;
        }
        listStatus.textContent = r.body.rows.length + " ओळी वाचल्या – खाली तपासा.";
        showReview(r.body.rows);
      })
      .catch(function () { listStatus.textContent = "⚠ नेटवर्क अडचण. पुन्हा प्रयत्न करा."; });
  }

  // फोटो: मोठा असेल तर लहान करून (२००० px, JPEG) पाठवतो – वेगवान आणि स्वस्त
  function downscale(file, maxSide) {
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(file), img = new Image();
      img.onload = function () {
        var s = Math.min(1, maxSide / Math.max(img.naturalWidth, img.naturalHeight));
        var c = document.createElement("canvas");
        c.width = Math.round(img.naturalWidth * s); c.height = Math.round(img.naturalHeight * s);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        c.toBlob(function (b) { b ? resolve(b) : reject(new Error("blob")); }, "image/jpeg", 0.86);
      };
      img.onerror = function () { URL.revokeObjectURL(url); reject(new Error("img")); };
      img.src = url;
    });
  }
  function onPhoto(e) {
    var f = e.target.files && e.target.files[0];
    e.target.value = "";
    if (!f) return;
    listStatus.textContent = "फोटो तयार करत आहे…";
    downscale(f, 2000).then(function (blob) {
      var fd = new FormData(); fd.append("image", blob, "list.jpg"); parseList(fd);
    }).catch(function () { listStatus.textContent = "⚠ फोटो उघडता आला नाही. दुसरा फोटो निवडा."; });
  }
  var camIn = document.getElementById("listCam"), galIn = document.getElementById("listGal");
  if (camIn) camIn.addEventListener("change", onPhoto);
  if (galIn) galIn.addEventListener("change", onPhoto);
  var readBtn = document.getElementById("listRead");
  if (readBtn) readBtn.addEventListener("click", function () {
    if (!listText.value.trim()) { listStatus.textContent = "आधी यादी टाईप/पेस्ट करा."; return; }
    var fd = new FormData(); fd.append("text", listText.value); parseList(fd);
  });

  document.getElementById("lrAdd").addEventListener("click", function () {
    var bad = 0, added = 0, missing = [];
    lr.forEach(function (r) { r._bad = false; });
    lr.forEach(function (r) {
      if (r.status === "skip") return;
      var q = toMilli(r.qty);
      var okRow = q != null && (r.product || ((r.custName || "").trim() && toPaise(r.custPrice) != null));
      if (!okRow) { r._bad = true; bad++; }
    });
    if (bad) {
      renderLR();
      document.querySelectorAll(".lr").forEach(function (n, i) { if (lr[i] && lr[i]._bad) n.classList.add("bad"); });
      listStatus.textContent = "⚠ " + bad + " ओळींत वस्तू/भाव/संख्या तपासा (लाल रंग) किंवा त्या वगळा.";
      var first = lrRows.querySelector(".lr.bad"); if (first) first.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    lr.forEach(function (r) {
      if (r.status === "skip") { missing.push(reqText(r)); return; }
      var tag = r.status === "alt" ? " (पर्यायी)" : "", p = r.product, q = toMilli(r.qty), it;
      if (!p) {
        it = { name: r.custName.trim() + tag, price: norm(r.custPrice), qty: r.qty, unit: "" };
      } else {
        var t = (p.tiers || []).filter(function (x) { return toMilli(x.qty) === q; })[0];
        if (t) it = { pid: p.id, tier: t.id, name: p.name + " – " + t.label + tag, barcode: p.barcode, price: t.price, qty: "1", unit: "", catPrice: "" };
        else it = { pid: p.id, name: p.name + tag, barcode: p.barcode, price: p.price, qty: r.qty,
                    unit: p.unit && p.unit !== "नग" ? p.unit : "", catPrice: p.price };
      }
      addItem(it, false, true);
      added++;
    });
    listReview.hidden = true; lr = [];
    listStatus.textContent = added + " वस्तू बिलात जोडल्या" + (missing.length ? " · न दिलेल्या: " + missing.join(", ") : "") + ". खाली बिल तपासा/बदला.";
    cartEl.scrollIntoView({ behavior: "smooth", block: "start" });
  });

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
