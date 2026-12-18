// Onward web app. Presentation only: every permission is enforced by the backend.
// The role shown here comes from the token's groups; the API checks the same claim.
(() => {
  const cfg = window.APP_CONFIG || {};
  const app = document.getElementById("app");
  const flashEl = document.getElementById("flash");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const $ = (sel, root = app) => root.querySelector(sel);
  const nextFrame = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---------------------------------------------------------------- small helpers
  function humanError(err) {
    const m = err?.message || String(err);
    if (/failed to fetch|networkerror|load failed/i.test(m)) return "Can't reach Onward. Check your connection and try again.";
    return m;
  }

  function flash(msg, kind = "") {
    flashEl.textContent = msg;
    flashEl.className = `toast show ${kind}`;
    clearTimeout(flash.t);
    flash.t = setTimeout(() => flashEl.classList.remove("show"), 4200);
  }
  const fail = (err) => flash(humanError(err), "error");

  function busy(btn, on) {
    btn.disabled = on;
    btn.classList.toggle("busy", on);
  }

  // The waybill code: the first six characters of the order id, as printed on the parcel label.
  const codeOf = (id) => String(id || "").replace(/-/g, "").slice(0, 6).toUpperCase();

  const timeFmt = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });
  const dayFmt = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
  function when(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const day = (x) => x.toDateString();
    const yesterday = new Date(); yesterday.setDate(yesterday.getDate() - 1);
    const t = timeFmt.format(d);
    if (day(d) === day(new Date())) return t;
    if (day(d) === day(yesterday)) return `Yesterday ${t}`;
    return `${dayFmt.format(d)}, ${t}`;
  }

  const ICON = {
    plus: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
    x: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>',
    camera: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h2l1.5-2h6l1.5 2h2A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5z"/><circle cx="12" cy="13" r="3.5"/></svg>',
    route: '<svg class="mark" viewBox="0 0 32 16" aria-hidden="true"><circle cx="5" cy="8" r="4"/><path d="M9 8h12"/><circle cx="26" cy="8" r="4" class="hollow"/></svg>',
  };
  const SPIN = '<span class="spin" aria-hidden="true"></span>';

  // ---------------------------------------------------------------- Cognito
  async function cognito(action, body) {
    const res = await fetch(`https://cognito-idp.${cfg.region}.amazonaws.com/`, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": `AWSCognitoIdentityProviderService.${action}`,
      },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || data.__type || "Request failed");
    return data;
  }

  const session = {
    get token() { return sessionStorage.getItem("idToken"); },
    set(result) { sessionStorage.setItem("idToken", result.IdToken); },
    clear() { sessionStorage.clear(); },
    claims() {
      const t = this.token;
      if (!t) return null;
      try {
        const c = JSON.parse(atob(t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
        return c.exp * 1000 > Date.now() ? c : null;
      } catch { return null; }
    },
  };

  function roleOf(claims) {
    const groups = claims?.["cognito:groups"] || [];
    if (groups.includes("riders")) return "rider";
    if (groups.includes("customers")) return "customer";
    return null;
  }

  async function signIn(email, password) {
    const r = await cognito("InitiateAuth", {
      AuthFlow: "USER_PASSWORD_AUTH",
      ClientId: cfg.userPoolClientId,
      AuthParameters: { USERNAME: email, PASSWORD: password },
    });
    if (r.ChallengeName === "NEW_PASSWORD_REQUIRED") {
      return renderNewPassword(r.Session, r.ChallengeParameters.USER_ID_FOR_SRP || email);
    }
    session.set(r.AuthenticationResult);
    route();
  }

  // ---------------------------------------------------------------- API
  async function api(path, options = {}) {
    const res = await fetch(cfg.apiUrl + path, {
      ...options,
      headers: { "Content-Type": "application/json", Authorization: session.token, ...(options.headers || {}) },
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) { session.clear(); route(); }
    if (!res.ok) throw new Error(data.message || `Request failed (${res.status})`);
    return data;
  }

  // Straight to S3 with the presigned POST, not through our backend. XHR only for upload progress.
  function uploadToS3(url, body, onProgress) {
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open("POST", url);
      x.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      x.onload = () => (x.status >= 200 && x.status < 300 ? resolve() : reject(new Error(`Upload failed (${x.status})`)));
      x.onerror = () => reject(new Error("Upload failed. Check your connection and try again."));
      x.send(body);
    });
  }

  // ---------------------------------------------------------------- waybills
  function itemsList(items) {
    return `<ul class="items">${(items || []).map((i) =>
      `<li><span class="qty">${esc(i.quantity)}×</span><span>${esc(i.name)}</span></li>`).join("")}</ul>`;
  }

  function routeLine({ from, to, fromNow = false, toNow = false }) {
    return `<div class="route">
      <div class="route-line"><span class="stop from"></span><span class="track"><i></i></span><span class="stop to"></span></div>
      <div class="route-labels"><span class="${fromNow ? "now" : ""}">${from}</span><span class="to-label ${toNow ? "now" : ""}">${to}</span></div>
    </div>`;
  }

  const stamp = (title, sub) => `<div class="stamp">${title}${sub ? `<small>${esc(sub)}</small>` : ""}</div>`;

  function customerWaybill(o) {
    const delivered = o.status === "DELIVERED";
    return `<article class="waybill ${delivered ? "delivered" : ""}" aria-label="Order ${codeOf(o.orderId)}">
      <div class="wb-head"><span class="code">${codeOf(o.orderId)}</span></div>
      ${delivered ? stamp("Delivered", when(o.deliveredAt)) : ""}
      ${itemsList(o.items)}
      <p class="addr">${esc(o.address)}</p>
      ${routeLine({ from: `Placed ${esc(when(o.createdAt))}`, to: "At the door", fromNow: !delivered, toNow: delivered })}
    </article>`;
  }

  function riderWaybill(o) {
    return `<article class="waybill" data-id="${esc(o.orderId)}" aria-label="Order ${codeOf(o.orderId)}">
      <div class="wb-head"><span class="code">${codeOf(o.orderId)}</span><span class="when">Placed ${esc(when(o.createdAt))}</span></div>
      <p class="addr big">${esc(o.address)}</p>
      ${itemsList(o.items)}
      ${o.note ? `<p class="note">${esc(o.note)}</p>` : ""}
      <label class="photo">
        <input type="file" accept="image/jpeg,image/png,image/webp,image/heic" capture="environment" aria-label="Doorstep photo for order ${codeOf(o.orderId)}">
        <span class="photo-empty">${ICON.camera}Take the doorstep photo<small>JPEG, PNG, WebP or HEIC, up to 10 MB</small></span>
        <img alt="">
        <span class="retake">Retake</span>
      </label>
      <button type="button" class="btn block complete" disabled>${SPIN}<span>Complete delivery</span></button>
      ${routeLine({ from: "Counter", to: "At the door", fromNow: true })}
    </article>`;
  }

  // Keyed list: unchanged cards stay put, new ones grow in, gone ones collapse out.
  function syncList(el, rows, { key, sig, render, animate, onChange, empty }) {
    el.querySelectorAll(":scope > :not(.slot)").forEach((n) => n.remove());
    const existing = new Map([...el.querySelectorAll(":scope > .slot:not(.leave)")].map((s) => [s.dataset.key, s]));
    let prev = null;
    for (const row of rows) {
      const k = key(row);
      const s = sig(row);
      let slot = existing.get(k);
      if (slot) {
        existing.delete(k);
        if (slot.dataset.sig !== s) {
          const before = slot.dataset.sig;
          slot.firstElementChild.innerHTML = render(row);
          slot.dataset.sig = s;
          onChange?.(slot, before, row);
        }
      } else {
        slot = document.createElement("div");
        slot.className = "slot";
        slot.dataset.key = k;
        slot.dataset.sig = s;
        slot.innerHTML = `<div class="clip">${render(row)}</div>`;
        if (animate && !reduced()) {
          slot.classList.add("enter");
          nextFrame().then(() => slot.classList.remove("enter"));
        }
      }
      const ref = prev ? prev.nextSibling : el.firstChild;
      if (ref !== slot) el.insertBefore(slot, ref);
      prev = slot;
    }
    existing.forEach((slot) => leave(slot, () => !el.querySelector(".slot") && (el.innerHTML = empty)));
    if (!rows.length && !el.querySelector(".slot")) el.innerHTML = empty;
  }

  function leave(slot, done) {
    slot.classList.add("leave");
    setTimeout(() => { slot.remove(); done?.(); }, reduced() ? 0 : 280);
  }

  const skeletons = (n) => Array.from({ length: n }, () => '<div class="skeleton" aria-hidden="true"></div>').join('<div style="height:12px"></div>');
  const emptyState = (title, body) => `<div class="empty">${ICON.route}<p>${title}</p><p class="hint">${body}</p></div>`;
  const errorBox = (msg) => `<div class="error-box"><span>${esc(msg)}</span><button class="text-btn retry" type="button">Try again</button></div>`;

  // Polling: lists update on their own while the tab is visible.
  const poll = {
    timer: null,
    start(fn, ms) {
      this.stop();
      this.fn = fn;
      this.timer = setInterval(() => !document.hidden && fn(), ms);
    },
    stop() { clearInterval(this.timer); this.timer = null; this.fn = null; },
  };
  document.addEventListener("visibilitychange", () => !document.hidden && poll.fn?.());

  // ---------------------------------------------------------------- auth screens
  const PITCH = `
    <div class="pitch">
      <h1>Order a delivery and <em>follow it to the door.</em></h1>
      <div class="pitch-stack" aria-hidden="true">
        ${customerWaybill({ orderId: "a41f7c", status: "PENDING", createdAt: new Date(Date.now() - 18 * 60e3).toISOString(),
          items: [{ quantity: 2, name: "Boxes of A4 printer paper" }, { quantity: 1, name: "Desk lamp" }], address: "18 Harbour Lane, second floor" })}
        ${customerWaybill({ orderId: "0f784d", status: "DELIVERED", createdAt: new Date(Date.now() - 95 * 60e3).toISOString(),
          deliveredAt: new Date(Date.now() - 41 * 60e3).toISOString(), items: [{ quantity: 3, name: "Bags of coffee beans, 1 kg" }], address: "4 Mill Street, Flat 2" })}
      </div>
    </div>`;

  function slip(html, onSubmit) {
    let door = $(".doorway");
    const swapping = Boolean(door);
    if (!door) {
      app.innerHTML = `<div class="doorway">${PITCH}<section class="slip"></section></div>`;
      door = $(".doorway");
    }
    const s = $(".slip", door);
    s.innerHTML = html;
    if (swapping && !reduced()) { s.classList.remove("screen-swap"); void s.offsetWidth; s.classList.add("screen-swap"); }
    const f = $("form", s);
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = $("button[type=submit]", f);
      busy(btn, true);
      try { await onSubmit(Object.fromEntries(new FormData(f))); }
      catch (err) { fail(err); }
      finally { if (btn.isConnected) busy(btn, false); }
    });
    if (matchMedia("(hover: hover)").matches) $("input", s)?.focus({ preventScroll: true });
    return s;
  }

  const submit = (label) => `<button type="submit" class="btn block">${SPIN}<span>${label}</span></button>`;

  function renderSignIn() {
    const s = slip(`
      <div><h2>Sign in</h2></div>
      <form>
        <label class="field"><span>Email</span><input name="email" type="email" required autocomplete="username"></label>
        <label class="field"><span>Password</span><input name="password" type="password" required autocomplete="current-password"></label>
        ${submit("Sign in")}
      </form>
      <div class="slip-foot">
        <p>New here? <button class="text-btn" type="button" id="to-signup">Create a customer account</button></p>
        <p class="hint">Riders: Onward sets up your account. Sign in with the temporary password from your invitation email.</p>
      </div>`,
      ({ email, password }) => signIn(email, password));
    $("#to-signup", s).onclick = renderSignUp;
  }

  function renderSignUp() {
    const s = slip(`
      <div><h2>Create a customer account</h2><p class="slip-sub">Order deliveries and follow each one to the door.</p></div>
      <form>
        <label class="field"><span>Email</span><input name="email" type="email" required autocomplete="username"></label>
        <label class="field"><span>Password</span><input name="password" type="password" required minlength="8" autocomplete="new-password">
          <small class="hint">At least 8 characters, with upper case, lower case and a number.</small></label>
        ${submit("Create account")}
      </form>
      <div class="slip-foot"><p>Already have an account? <button class="text-btn" type="button" id="to-signin">Sign in</button></p></div>`,
      async ({ email, password }) => {
        await cognito("SignUp", {
          ClientId: cfg.userPoolClientId,
          Username: email,
          Password: password,
          UserAttributes: [{ Name: "email", Value: email }],
        });
        renderConfirm(email, password);
      });
    $("#to-signin", s).onclick = renderSignIn;
  }

  function renderConfirm(email, password) {
    const s = slip(`
      <div><h2>Check your email</h2><p class="slip-sub">Enter the code we sent to <b>${esc(email)}</b>.</p></div>
      <form>
        <label class="field"><span>Code</span><input class="code-input" name="code" required inputmode="numeric" autocomplete="one-time-code" maxlength="8"></label>
        ${submit("Confirm and sign in")}
      </form>
      <div class="slip-foot"><p>No email? <button class="text-btn" type="button" id="resend">Send a new code</button></p></div>`,
      async ({ code }) => {
        await cognito("ConfirmSignUp", { ClientId: cfg.userPoolClientId, Username: email, ConfirmationCode: code.trim() });
        await signIn(email, password);
      });
    $("#resend", s).onclick = () =>
      cognito("ResendConfirmationCode", { ClientId: cfg.userPoolClientId, Username: email })
        .then(() => flash(`New code sent to ${email}`), fail);
  }

  function renderNewPassword(sessionToken, username) {
    slip(`
      <div><h2>Choose your password</h2><p class="slip-sub">The password in your invitation only works once. Pick one only you know.</p></div>
      <form>
        <label class="field"><span>New password</span><input name="password" type="password" required minlength="8" autocomplete="new-password">
          <small class="hint">At least 8 characters, with upper case, lower case and a number.</small></label>
        ${submit("Save and sign in")}
      </form>`,
      async ({ password }) => {
        const r = await cognito("RespondToAuthChallenge", {
          ClientId: cfg.userPoolClientId,
          ChallengeName: "NEW_PASSWORD_REQUIRED",
          Session: sessionToken,
          ChallengeResponses: { USERNAME: username, NEW_PASSWORD: password },
        });
        session.set(r.AuthenticationResult);
        route();
      });
  }

  // ---------------------------------------------------------------- customer
  function renderCustomer() {
    app.innerHTML = `
      <div class="desk">
        <section aria-labelledby="orders-h">
          <div class="col-head">
            <h1 id="orders-h">Your deliveries<span class="count" id="count"></span></h1>
            <span class="live" id="live" hidden>Live</span>
          </div>
          <div class="list" id="orders">${skeletons(3)}</div>
        </section>
        <aside class="panel" id="panel" aria-labelledby="new-h">
          <div class="panel-head">
            <h2 id="new-h">New delivery</h2>
            <button class="icon-btn sheet-close" type="button" id="close" aria-label="Close">${ICON.x}</button>
          </div>
          <form id="order">
            <div class="lines">
              <div class="lines-head"><span>Item</span><span>Qty</span><span></span></div>
              <div id="lines" class="lines"></div>
              <button type="button" class="text-btn add-line" id="add">${ICON.plus}Add another item</button>
            </div>
            <label class="field"><span>Delivery address</span><textarea name="address" rows="2" required minlength="5" placeholder="Street, number, floor or flat"></textarea></label>
            <label class="field"><span>Note for the rider <i>optional</i></span><input name="note" maxlength="300" placeholder="Gate code, leave with the neighbour…"></label>
            ${submit("Place order")}
          </form>
        </aside>
      </div>
      <button class="btn fab" type="button" id="open-sheet">${ICON.plus}New delivery</button>
      <div class="scrim" id="scrim"></div>`;

    const linesEl = $("#lines");
    const syncRemove = () => {
      const rows = linesEl.querySelectorAll(".line");
      rows.forEach((r) => ($(".icon-btn", r).disabled = rows.length === 1));
    };
    const addLine = (focus) => {
      linesEl.insertAdjacentHTML("beforeend", `
        <div class="line${focus ? " enter" : ""}">
          <input name="name" required maxlength="100" aria-label="Item" placeholder="What are we carrying?">
          <input name="quantity" type="number" min="1" max="99" value="1" required aria-label="Quantity">
          <button type="button" class="icon-btn" aria-label="Remove item">${ICON.x}</button>
        </div>`);
      const line = linesEl.lastElementChild;
      $(".icon-btn", line).onclick = () => { line.remove(); syncRemove(); };
      syncRemove();
      if (focus) $("input", line).focus();
    };
    addLine(false);
    $("#add").onclick = () => addLine(true);

    const sheet = (open) => {
      document.body.classList.toggle("sheet", open);
      if (open) setTimeout(() => $("#lines input")?.focus({ preventScroll: true }), 320);
    };
    $("#open-sheet").onclick = () => sheet(true);
    $("#close").onclick = $("#scrim").onclick = () => sheet(false);
    // A block body on purpose: an on-handler that returns false cancels the keystroke.
    document.onkeydown = (e) => { if (e.key === "Escape") sheet(false); };

    const f = $("#order");
    f.onsubmit = async (e) => {
      e.preventDefault();
      const btn = $("button[type=submit]", f);
      busy(btn, true);
      const names = [...f.querySelectorAll("[name=name]")].map((i) => i.value);
      const qtys = [...f.querySelectorAll("[name=quantity]")].map((i) => parseInt(i.value, 10));
      try {
        const placed = await api("/orders", {
          method: "POST",
          body: JSON.stringify({
            items: names.map((name, i) => ({ name, quantity: qtys[i] })),
            address: f.address.value,
            note: f.note.value || undefined,
          }),
        });
        if (placed?.orderId) recent.set(placed.orderId, placed);
        f.reset(); linesEl.innerHTML = ""; addLine(false);
        sheet(false);
        await loadOrders();
      } catch (err) { fail(err); }
      finally { busy(btn, false); }
    };

    loadOrders.first = true;
    loadOrders();
    poll.start(() => loadOrders(), 10_000);
  }

  const recent = new Map();

  async function loadOrders() {
    const el = $("#orders");
    if (!el) return;
    try {
      const { orders } = await api("/orders");
      if (!el.isConnected) return;
      // A read right after the write can miss the new order: keep the one the API returned until it shows up.
      recent.forEach((o, id) => (orders.some((x) => x.orderId === id) ? recent.delete(id) : orders.push(o)));
      orders.sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)));
      syncList(el, orders, {
        key: (o) => o.orderId,
        sig: (o) => `${o.status}|${o.deliveredAt || ""}`,
        render: customerWaybill,
        animate: !loadOrders.first,
        empty: emptyState("No deliveries yet", "Place your first order and its route shows up here."),
        onChange: (slot, before, o) => {
          if (before.startsWith("PENDING") && o.status === "DELIVERED" && !reduced()) {
            $(".waybill", slot).classList.add("just-delivered");
          }
        },
      });
      loadOrders.first = false;
      $("#count").textContent = orders.length || "";
      $("#live").hidden = !orders.some((o) => o.status !== "DELIVERED");
    } catch (err) {
      if (!el.isConnected) return;
      if (loadOrders.first) {
        el.innerHTML = errorBox(humanError(err));
        $(".retry", el).onclick = () => { el.innerHTML = skeletons(2); loadOrders(); };
      }
    }
  }

  // ---------------------------------------------------------------- rider
  const handedOver = new Set();

  function renderRider() {
    app.innerHTML = `
      <div class="desk single">
        <section aria-labelledby="open-h">
          <div class="col-head">
            <h1 id="open-h">Open orders<span class="count" id="count"></span></h1>
            <span class="live">Live</span>
          </div>
          <div class="list rider-list" id="open">${skeletons(2)}</div>
        </section>
      </div>`;
    loadOpen.first = true;
    loadOpen();
    poll.start(() => loadOpen(), 15_000);
  }

  async function loadOpen() {
    const el = $("#open");
    if (!el) return;
    try {
      const { orders } = await api("/deliveries");
      if (!el.isConnected) return;
      const open = orders.filter((o) => !handedOver.has(o.orderId));
      open.sort((a, b) => String(a.createdAt).localeCompare(String(b.createdAt)));
      syncList(el, open, {
        key: (o) => o.orderId,
        sig: (o) => JSON.stringify([o.items, o.address, o.note]),
        render: riderWaybill,
        animate: !loadOpen.first,
        empty: emptyState("No open orders right now", "New orders appear here on their own."),
      });
      loadOpen.first = false;
      $("#count").textContent = open.length || "";
      wireRiderCards(el);
    } catch (err) {
      if (!el.isConnected) return;
      if (loadOpen.first) {
        el.innerHTML = errorBox(humanError(err));
        $(".retry", el).onclick = () => { el.innerHTML = skeletons(2); loadOpen(); };
      }
    }
  }

  function wireRiderCards(el) {
    el.querySelectorAll(".waybill[data-id]:not([data-wired])").forEach((card) => {
      card.dataset.wired = "1";
      const input = $("input[type=file]", card);
      const photo = $(".photo", card);
      const img = $("img", photo);
      const btn = $(".complete", card);
      input.onchange = () => {
        const file = input.files[0];
        if (img.src) URL.revokeObjectURL(img.src);
        photo.classList.toggle("has", Boolean(file));
        btn.disabled = !file;
        if (!file) return;
        img.onerror = () => { $(".photo-empty", photo).firstChild.nextSibling.textContent = `${file.name} ready`; photo.classList.remove("has"); };
        img.src = URL.createObjectURL(file);
      };
      btn.onclick = () => completeDelivery(card);
    });
  }

  async function completeDelivery(card) {
    const file = $("input[type=file]", card).files[0];
    if (!file) return flash("Take the doorstep photo first");
    const btn = $(".complete", card);
    const bar = $(".track > i", card);
    const label = $(".to-label", card);
    busy(btn, true);
    card.classList.add("sending");
    try {
      const { url, fields, maxBytes } = await api(`/deliveries/${card.dataset.id}/photo`, {
        method: "POST",
        body: JSON.stringify({ contentType: file.type || "image/jpeg" }),
      });
      if (file.size > maxBytes) throw new Error(`That photo is over ${Math.round(maxBytes / 1e6)} MB. Take a smaller one.`);
      const body = new FormData();
      Object.entries(fields).forEach(([k, v]) => body.append(k, v));
      body.append("file", file); // must be last
      await uploadToS3(url, body, (p) => {
        bar.style.transform = `scaleX(${p})`;
        label.textContent = `Uploading ${Math.round(p * 100)}%`;
      });
      handedOver.add(card.dataset.id);
      card.classList.remove("sending");
      card.classList.add("handed");
      bar.style.transform = "";
      label.textContent = "At the door";
      $(".when", card).hidden = true;
      card.insertAdjacentHTML("afterbegin", stamp("Handed over", timeFmt.format(new Date())));
      btn.hidden = true;
      const slot = card.closest(".slot");
      const list = slot.parentElement;
      setTimeout(() => leave(slot, () => {
        const n = list.querySelectorAll(".slot:not(.leave)").length;
        $("#count").textContent = n || "";
        if (!n) list.innerHTML = emptyState("All handed over", "New orders appear here on their own.");
      }), reduced() ? 600 : 1400);
    } catch (err) {
      card.classList.remove("sending");
      bar.style.transform = "";
      label.textContent = "At the door";
      busy(btn, false);
      fail(err);
    }
  }

  // ---------------------------------------------------------------- routing
  function route() {
    poll.stop();
    document.body.classList.remove("sheet");
    document.onkeydown = null;
    const claims = session.claims();
    const account = document.getElementById("account");
    const who = document.getElementById("who");
    if (!cfg.apiUrl) {
      app.innerHTML = `<div class="desk single"><div class="error-box">config.js is missing. Run frontend/scripts/write-config.sh.</div></div>`;
      return;
    }
    if (!claims) {
      session.clear(); account.hidden = true; who.textContent = "";
      return renderSignIn();
    }
    const role = roleOf(claims);
    account.hidden = false;
    who.innerHTML = role === "rider" ? `<b>Rider</b>&ensp;${esc(claims.email)}` : esc(claims.email);
    if (role === "rider") return renderRider();
    if (role === "customer") return renderCustomer();
    app.innerHTML = `<div class="desk single"><div class="empty"><p>Your account has no role yet</p><p class="hint">Sign out and sign in again. If it stays like this, ask Onward to add you as a rider or customer.</p></div></div>`;
  }

  document.getElementById("signout").onclick = () => { session.clear(); route(); };
  route();
})();
