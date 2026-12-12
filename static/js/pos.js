/* MediTrack point of sale. The server re-checks everything: prices, stock, FEFO, schedules, discounts. */
(function () {
  "use strict";
  const root = document.querySelector("[data-pos]");
  if (!root) return;

  const $ = (sel, el) => (el || root).querySelector(sel);
  const currency = root.dataset.currency || "";
  const maxDiscount = parseFloat(root.dataset.maxDiscount || "0");
  const canSupervise = root.dataset.canSupervise === "1";
  const csrf = $('input[name="csrfmiddlewaretoken"]').value;

  const els = {
    search: $("#pos-search"), results: $("[data-results]"), status: $("[data-search-status]"),
    lines: $("[data-lines]"), empty: $("[data-cart-empty]"), totals: $("[data-totals]"),
    subtotal: $("[data-subtotal]"), total: $("[data-total]"), discount: $("#pos-discount"),
    rx: $("[data-rx]"), rxTitle: $("[data-rx-title]"), rxIntro: $("[data-rx-intro]"), rxFields: $("[data-rx-fields]"),
    customer: $("[data-customer]"), payment: $("[data-payment]"), method: $("#pay-method"),
    amount: $("#pay-amount"), payRef: $("[data-pay-ref]"), ref: $("#pay-ref"), change: $("[data-change]"),
    errors: $("[data-errors]"), complete: $("[data-complete]"), clear: $("[data-clear]"),
    main: $("[data-cart-main]"), done: $("[data-done]"), doneText: $("[data-done-text]"), doneTitle: $("[data-done-title]"),
    receipt: $("[data-receipt]"), next: $("[data-next]"), bar: $("[data-pos-bar]"),
    barTotal: $("[data-bar-total]"), barCount: $("[data-bar-count]"),
  };

  /** cart: Map product id -> {product, qty} */
  const cart = new Map();
  let lastResults = [];
  let amountTouched = false;
  let saleId = newId();
  let busy = false;

  function newId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
      const r = (Math.random() * 16) | 0;
      return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
    });
  }
  const cents = (s) => Math.round(parseFloat(s || "0") * 100) || 0;
  const fmt = (c) => currency + (c / 100).toLocaleString("en-NG", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  const icon = (name) => `<svg class="icon icon--s" aria-hidden="true" focusable="false"><use href="#i-${name}"></use></svg>`;

  /* ---------- Search ---------- */
  let timer = null;
  let controller = null;
  async function search(q) {
    if (controller) controller.abort();
    controller = new AbortController();
    try {
      const res = await fetch(`${root.dataset.searchUrl}?q=${encodeURIComponent(q)}`, { signal: controller.signal, headers: { "X-Requested-With": "fetch" } });
      if (!res.ok) throw new Error("search failed");
      return await res.json();
    } catch (e) {
      if (e.name === "AbortError") return null;
      els.status.textContent = "Search is not responding. Check the connection and try again.";
      return null;
    }
  }

  function renderResults(data) {
    lastResults = data.results;
    if (!data.results.length) {
      els.results.innerHTML = `<li class="muted">No active product matches “${esc(els.search.value)}”.</li>`;
      els.status.textContent = "No matches.";
      return;
    }
    els.status.textContent = `${data.results.length} match${data.results.length === 1 ? "" : "es"}.`;
    els.results.innerHTML = data.results.map((p) => {
      const blocked = !p.allowed || p.stock <= 0;
      let stock;
      if (!p.allowed) stock = `<span class="status status--danger">${icon("x-circle")}Not permitted for this business</span>`;
      else if (p.stock <= 0) stock = `<span class="status status--out">${icon("x-circle")}Out of sellable stock</span>`;
      else stock = `<span class="status status--ok">${icon("check")}${p.stock} ${esc(p.unit)} in stock</span>`;
      const rx = p.rx ? `<span class="rx">${icon("rx")}Prescription only</span>` : (p.pharmacist ? `<span class="rx">Pharmacist supervision</span>` : "");
      const exp = p.next_expiry ? `<span>Next batch <span class="label-print">${esc(p.next_batch)}</span> exp <span class="label-print">${esc(p.next_expiry)}</span></span>` : "";
      const expired = p.expired > 0 ? `<span class="status status--expired">${p.expired} expired, not sellable</span>` : "";
      return `<li><button type="button" class="result" data-add="${p.id}" ${blocked ? 'aria-disabled="true"' : ""}>
        <span><span class="cell-title">${esc(p.name)}</span><span class="cell-sub">${esc(p.generic || "")}</span></span>
        <span class="price">${fmt(cents(p.price))}</span>
        <span class="meta">${stock}${rx}${exp}${expired}</span>
      </button></li>`;
    }).join("");
  }

  els.search.addEventListener("input", () => {
    clearTimeout(timer);
    const q = els.search.value.trim();
    timer = setTimeout(async () => {
      const data = await search(q);
      if (data) renderResults(data);
    }, 180);
  });

  els.search.addEventListener("keydown", async (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    clearTimeout(timer);
    const q = els.search.value.trim();
    if (!q) return;
    const data = await search(q);
    if (!data) return;
    renderResults(data);
    const pick = data.exact_id ? data.results.find((r) => r.id === data.exact_id) : (data.results.length ? data.results[0] : null);
    if (pick && addProduct(pick)) {
      els.search.value = "";
      els.search.focus();
    }
  });

  els.results.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-add]");
    if (!btn) return;
    const p = lastResults.find((r) => String(r.id) === btn.dataset.add);
    if (p) addProduct(p);
  });

  /* ---------- Cart ---------- */
  function addProduct(p) {
    if (!p.allowed) { showErrors([`${p.name} is not permitted for this business type.`]); return false; }
    if (p.stock <= 0) { showErrors([`${p.name} has no sellable stock. Expired batches cannot be sold.`]); return false; }
    const line = cart.get(p.id);
    if (line) {
      if (line.qty >= p.stock) { showErrors([`Only ${p.stock} ${p.unit} of ${p.name} in sellable stock.`]); return false; }
      line.qty += 1;
      line.product = p;
    } else {
      cart.set(p.id, { product: p, qty: 1 });
    }
    clearErrors();
    els.status.textContent = `${p.name} added. ${cart.get(p.id).qty} in the sale.`;
    render();
    return true;
  }

  function setQty(id, qty) {
    const line = cart.get(id);
    if (!line) return;
    if (!Number.isFinite(qty) || qty < 1) qty = 1;
    if (qty > line.product.stock) {
      showErrors([`Only ${line.product.stock} ${line.product.unit} of ${line.product.name} in sellable stock.`]);
      qty = line.product.stock;
    }
    line.qty = qty;
    render();
  }

  els.lines.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const id = parseInt(btn.closest("[data-line]").dataset.line, 10);
    const line = cart.get(id);
    if (btn.dataset.act === "inc") setQty(id, line.qty + 1);
    if (btn.dataset.act === "dec") { if (line.qty > 1) setQty(id, line.qty - 1); }
    if (btn.dataset.act === "remove") { cart.delete(id); els.status.textContent = `${line.product.name} removed.`; render(); els.search.focus(); }
  });
  els.lines.addEventListener("change", (e) => {
    if (!e.target.matches("input[data-qty]")) return;
    setQty(parseInt(e.target.closest("[data-line]").dataset.line, 10), parseInt(e.target.value, 10));
  });

  function totals() {
    let subtotal = 0;
    cart.forEach(({ product, qty }) => { subtotal += cents(product.price) * qty; });
    let discount = Math.max(0, cents(els.discount.value));
    return { subtotal, discount, total: Math.max(0, subtotal - discount) };
  }

  function render() {
    const has = cart.size > 0;
    els.empty.hidden = has;
    [els.totals, els.payment, els.customer, els.complete, els.clear].forEach((el) => { if (el) el.hidden = !has; });
    els.bar.hidden = !has;

    els.lines.innerHTML = Array.from(cart.values()).map(({ product: p, qty }) => `
      <li class="cart-line" data-line="${p.id}">
        <div><span class="name">${esc(p.name)}</span>
          <span class="cell-sub">${fmt(cents(p.price))} per ${esc(p.unit)}${p.rx ? ", prescription only" : (p.pharmacist ? ", pharmacist supervision" : "")}</span></div>
        <div class="line-total">${fmt(cents(p.price) * qty)}</div>
        <div class="controls">
          <div class="stepper">
            <button type="button" class="icon-btn" data-act="dec" ${qty <= 1 ? "disabled" : ""}>${icon("minus")}<span class="visually-hidden">One fewer ${esc(p.name)}</span></button>
            <label class="visually-hidden" for="qty-${p.id}">Quantity of ${esc(p.name)}</label>
            <input type="number" id="qty-${p.id}" data-qty min="1" max="${p.stock}" value="${qty}" inputmode="numeric">
            <button type="button" class="icon-btn" data-act="inc" ${qty >= p.stock ? "disabled" : ""}>${icon("plus")}<span class="visually-hidden">One more ${esc(p.name)}</span></button>
          </div>
        </div>
        <div style="text-align:right"><button type="button" class="btn btn--quiet" data-act="remove">Remove<span class="visually-hidden"> ${esc(p.name)}</span></button></div>
      </li>`).join("");

    const t = totals();
    els.subtotal.textContent = fmt(t.subtotal);
    els.total.textContent = fmt(t.total);
    els.barTotal.textContent = fmt(t.total);
    let count = 0; cart.forEach((l) => { count += l.qty; });
    els.barCount.textContent = `${count} item${count === 1 ? "" : "s"}`;
    if (!amountTouched) els.amount.value = (t.total / 100).toFixed(2);
    updateChange();

    // Prescription / pharmacist box
    const lines = Array.from(cart.values());
    const needsRx = lines.some((l) => l.product.rx);
    const needsPharm = needsRx || lines.some((l) => l.product.pharmacist);
    els.rx.hidden = !needsPharm;
    els.rxFields.hidden = !needsRx;
    els.rxTitle.textContent = needsRx ? "Prescription required" : "Pharmacist supervision required";
    els.rxIntro.textContent = needsRx
      ? "This sale includes a prescription-only medicine. Record the prescription before completing the sale."
      : "This sale includes a pharmacy medicine that must be sold under a registered pharmacist's supervision.";
  }

  function updateChange() {
    const t = totals();
    const paid = cents(els.amount.value);
    const change = paid - t.total;
    els.change.textContent = change >= 0 ? fmt(change) : `Short by ${fmt(-change)}`;
    els.change.className = change >= 0 ? "" : "status status--danger";
  }

  els.discount.addEventListener("input", () => {
    const t = totals();
    if (t.subtotal && maxDiscount < 100 && t.discount > t.subtotal * maxDiscount / 100) {
      showErrors([`Your role can give at most ${maxDiscount}% discount (${fmt(Math.floor(t.subtotal * maxDiscount / 100))} on this sale).`]);
    } else clearErrors();
    render();
  });
  els.amount.addEventListener("input", () => { amountTouched = true; updateChange(); });
  els.method.addEventListener("change", () => { els.payRef.hidden = els.method.value === "cash"; });
  els.payRef.hidden = els.method.value === "cash";

  els.clear.addEventListener("click", () => {
    if (!window.confirm("Remove every item from this sale?")) return;
    reset();
  });

  /* ---------- Errors ---------- */
  function showErrors(list) {
    els.errors.innerHTML = `<div class="msg msg--error">${icon("alert").replace("icon--s", "")}<div class="msg-body">${
      list.length === 1 ? esc(list[0]) : "<ul>" + list.map((m) => `<li>${esc(m)}</li>`).join("") + "</ul>"}</div></div>`;
  }
  function clearErrors() { els.errors.innerHTML = ""; }

  /* ---------- Complete ---------- */
  function setBusy(on) {
    busy = on;
    const btn = els.complete;
    if (on) { btn.style.minWidth = btn.offsetWidth + "px"; btn.setAttribute("aria-busy", "true"); btn.disabled = true; $("[data-label]", btn).textContent = "Completing sale…"; }
    else { btn.removeAttribute("aria-busy"); btn.disabled = false; $("[data-label]", btn).textContent = "Complete sale"; }
  }

  els.complete.addEventListener("click", async () => {
    if (busy || !cart.size) return;
    const t = totals();
    const payload = {
      client_uuid: saleId,
      items: Array.from(cart.values()).map((l) => ({ product_id: l.product.id, quantity: l.qty })),
      discount: (t.discount / 100).toFixed(2),
      payments: [{ method: els.method.value, amount: els.amount.value || "0", reference: els.ref.value }],
      customer_name: $("#cust-name").value, customer_phone: $("#cust-phone").value,
    };
    if (!els.rx.hidden) {
      if (!els.rxFields.hidden) {
        payload.prescription = {};
        root.querySelectorAll("[data-rx-input]").forEach((inp) => { payload.prescription[inp.dataset.rxInput] = inp.value; });
      }
      if (!canSupervise) {
        payload.supervisor_email = $("#sup-email").value;
        payload.supervisor_password = $("#sup-password").value;
      }
    }
    setBusy(true);
    clearErrors();
    try {
      const res = await fetch(root.dataset.completeUrl, {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(payload),
      });
      let data = null;
      try { data = await res.json(); } catch (_) { /* non-JSON */ }
      if (res.ok && data && data.ok) {
        const pw = $("#sup-password"); if (pw) pw.value = "";
        els.main.hidden = true;
        els.bar.hidden = true;
        els.done.hidden = false;
        els.doneTitle.textContent = `Sale ${data.number} completed`;
        els.doneText.textContent = `Total ${fmt(cents(data.total))}. Change to give: ${fmt(cents(data.change))}.`;
        els.receipt.href = data.receipt_url;
        els.done.focus();
        // Stock has changed: refresh the visible results so counts are current.
        search(els.search.value.trim()).then((d) => { if (d) renderResults(d); });
      } else if (data && data.errors) {
        showErrors(data.errors);
      } else if (res.status === 403) {
        showErrors(["Your session has ended or you no longer have permission to sell. Sign in again; the cart on this screen is kept until you reload."]);
      } else {
        showErrors(["The sale was not completed because the server did not respond as expected. Nothing was charged; try again."]);
      }
    } catch (e) {
      showErrors(["No connection to MediTrack. The sale was not recorded. Check the network and press Complete sale again; it will not be recorded twice."]);
    } finally {
      setBusy(false);
    }
  });

  function reset() {
    cart.clear();
    amountTouched = false;
    saleId = newId();
    els.discount.value = "0";
    els.amount.value = "";
    els.ref.value = "";
    root.querySelectorAll("[data-rx-input], #cust-name, #cust-phone, #sup-email, #sup-password").forEach((i) => { i.value = ""; });
    clearErrors();
    render();
  }

  els.next.addEventListener("click", () => {
    reset();
    els.done.hidden = true;
    els.main.hidden = false;
    els.results.innerHTML = "";
    els.search.value = "";
    els.search.focus();
  });

  // Warn before losing an unfinished sale.
  window.addEventListener("beforeunload", (e) => {
    if (cart.size && els.done.hidden) { e.preventDefault(); e.returnValue = ""; }
  });

  render();
  search("").then((d) => { if (d) renderResults(d); });
})();
