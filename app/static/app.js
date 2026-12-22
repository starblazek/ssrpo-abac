(() => {
  const ACTION_ORDER = [
    { key: "start_work", label: "Взять в работу", cls: "btn-primary" },
    { key: "return_to_created", label: "Вернуть в «создана»", cls: "btn-warning-outline" },
    { key: "complete", label: "Отметить выполненной", cls: "btn-success" },
    { key: "return_to_work", label: "Вернуть в работу", cls: "btn-warning-outline" },
    { key: "confirm", label: "Подтвердить", cls: "btn-confirm" },
  ];

  const MATRIX_ACTIONS = ["view", ...ACTION_ORDER.map((a) => a.key)];

  const state = {
    meta: null,
    user: null,
    tickets: [],
    ticketsMeta: { visible_count: 0, total_count: 0, hidden_count: 0 },
    activeTab: "tickets",
  };

  // --- Утилиты ---

  function esc(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function extractErrorMessage(data, fallback) {
    const detail = data?.detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail;
    }
    if (detail && typeof detail === "object" && !Array.isArray(detail) && detail.reason) {
      return String(detail.reason);
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const messages = detail
        .map((item) => {
          const msg = typeof item?.msg === "string" ? item.msg : JSON.stringify(item);
          return msg.replace(/^Value error,\s*/i, "");
        })
        .filter(Boolean);
      if (messages.length > 0) {
        return messages.join("; ");
      }
    }
    return fallback;
  }

  function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    const el = document.createElement("div");
    el.className = `toast toast-${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 4500);
  }

  async function api(url, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const resp = await fetch(url, {
      credentials: "same-origin",
      ...options,
      headers,
    });
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
    return { ok: resp.ok, status: resp.status, data };
  }

  function attrBadge(prefix, rawValue, label) {
    const isWildcard = rawValue === "*" || rawValue == null || rawValue === "";
    const cls = isWildcard ? "badge badge-wildcard" : "badge badge-attr";
    return `<span class="${cls}">${esc(prefix)}: ${esc(label)}</span>`;
  }

  function roleBadge(role, label) {
    return `<span class="badge badge-role-${esc(role)}">${esc(label)}</span>`;
  }

  function statusBadge(status, label) {
    return `<span class="badge badge-status-${esc(status)}">${esc(label)}</span>`;
  }

  function openModal(id) {
    document.getElementById(id).classList.remove("hidden");
  }

  function closeModal(id) {
    document.getElementById(id).classList.add("hidden");
  }

  // --- Инициализация ---

  async function init() {
    bindEvents();
    const metaRes = await api("/api/meta");
    if (!metaRes.ok) {
      showToast("Не удалось загрузить метаданные с сервера.", "error");
      return;
    }
    state.meta = metaRes.data;
    document.getElementById("demo-password-hint").textContent = state.meta.demo_password;
    populateSelects();
    renderUserCards("quick-users-list", false);

    const meRes = await api("/api/auth/me");
    if (meRes.ok && meRes.data?.user) {
      state.user = meRes.data.user;
      enterApp();
    } else {
      showLogin();
    }
  }

  function populateSelects() {
    const statusSel = document.getElementById("filter-status");
    const workSel = document.getElementById("filter-work-type");
    const distSel = document.getElementById("filter-district");
    const newWorkSel = document.getElementById("ticket-work-type");
    const newDistSel = document.getElementById("ticket-district");

    Object.entries(state.meta.statuses).forEach(([k, v]) => {
      statusSel.insertAdjacentHTML("beforeend", `<option value="${esc(k)}">${esc(v)}</option>`);
    });
    Object.entries(state.meta.work_types).forEach(([k, v]) => {
      workSel.insertAdjacentHTML("beforeend", `<option value="${esc(k)}">${esc(v)}</option>`);
      newWorkSel.insertAdjacentHTML("beforeend", `<option value="${esc(k)}">${esc(v)}</option>`);
    });
    Object.entries(state.meta.districts).forEach(([k, v]) => {
      distSel.insertAdjacentHTML("beforeend", `<option value="${esc(k)}">${esc(v)}</option>`);
      newDistSel.insertAdjacentHTML("beforeend", `<option value="${esc(k)}">${esc(v)}</option>`);
    });
  }

  function bindEvents() {
    // Вход
    document.getElementById("login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const username = document.getElementById("login-username").value.trim();
      const password = document.getElementById("login-password").value;
      await performLogin(username, password);
    });

    // Кнопки шапки
    document.getElementById("btn-logout").addEventListener("click", async () => {
      await api("/api/auth/logout", { method: "POST" });
      state.user = null;
      showLogin();
    });

    document.getElementById("btn-switch-user").addEventListener("click", () => {
      renderUserCards("switch-users-list", true);
      openModal("modal-switch-user");
    });

    document.getElementById("btn-new-ticket").addEventListener("click", () => {
      document.getElementById("new-ticket-error").classList.add("hidden");
      openModal("modal-new-ticket");
    });

    // Вкладки
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchTab(btn.dataset.tab);
      });
    });

    // Фильтры
    ["filter-status", "filter-work-type", "filter-district"].forEach((id) => {
      document.getElementById(id).addEventListener("change", renderTickets);
    });
    document.getElementById("btn-reset-filters").addEventListener("click", () => {
      document.getElementById("filter-status").value = "";
      document.getElementById("filter-work-type").value = "";
      document.getElementById("filter-district").value = "";
      renderTickets();
    });

    // Обновление таблиц
    document.getElementById("btn-refresh-matrix").addEventListener("click", loadMatrix);
    document.getElementById("btn-refresh-audit").addEventListener("click", loadAudit);

    // Закрытие модалок
    document.querySelectorAll("[data-close]").forEach((el) => {
      el.addEventListener("click", () => closeModal(el.dataset.close));
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        document.querySelectorAll(".modal:not(.hidden)").forEach((m) => m.classList.add("hidden"));
      }
    });

    // Создание заявки
    document.getElementById("new-ticket-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = document.getElementById("new-ticket-error");
      errBox.classList.add("hidden");

      const payload = {
        title: document.getElementById("ticket-title").value.trim(),
        work_type: document.getElementById("ticket-work-type").value,
        district: document.getElementById("ticket-district").value,
        description: document.getElementById("ticket-description").value.trim(),
      };

      const res = await api("/api/tickets", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      if (!res.ok) {
        errBox.textContent = extractErrorMessage(res.data, "Не удалось создать заявку.");
        errBox.classList.remove("hidden");
        return;
      }

      document.getElementById("new-ticket-form").reset();
      closeModal("modal-new-ticket");
      showToast(`Заявка #${res.data.item.id} создана со статусом «создана».`, "success");
      await refreshCurrentView();
    });
  }

  // --- Авторизация ---

  function showLogin() {
    document.getElementById("login-view").classList.remove("hidden");
    document.getElementById("app-view").classList.add("hidden");
    document.getElementById("login-error").classList.add("hidden");
  }

  async function performLogin(username, password) {
    const errBox = document.getElementById("login-error");
    errBox.classList.add("hidden");

    const res = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });

    if (!res.ok) {
      const msg = extractErrorMessage(res.data, "Ошибка входа.");
      errBox.textContent = msg;
      errBox.classList.remove("hidden");
      showToast(msg, "error");
      return;
    }

    state.user = res.data.user;
    closeModal("modal-switch-user");
    showToast(`Вход выполнен: ${state.user.full_name} (${state.user.role_label})`, "success");
    await enterApp();
  }

  function renderUserCards(containerId, highlightCurrent) {
    const container = document.getElementById(containerId);
    container.innerHTML = "";
    state.meta.users.forEach((u) => {
      const btn = document.createElement("button");
      btn.type = "button";
      const isCurrent = highlightCurrent && state.user && state.user.id === u.id;
      btn.className = `user-pick-card${isCurrent ? " is-current" : ""}`;
      btn.innerHTML = `
        <div>${roleBadge(u.role, u.role_label)}</div>
        <div class="user-pick-name">${esc(u.full_name)}</div>
        <div class="user-pick-login"><code>${esc(u.username)}</code>${isCurrent ? " · текущий" : ""}</div>
        <div class="user-pick-attrs">
          ${attrBadge("вид работ", u.work_type, u.work_type_label)}
          ${attrBadge("район", u.district, u.district_label)}
        </div>
      `;
      btn.addEventListener("click", () => performLogin(u.username, state.meta.demo_password));
      container.appendChild(btn);
    });
  }

  async function enterApp() {
    document.getElementById("login-view").classList.add("hidden");
    document.getElementById("app-view").classList.remove("hidden");
    document.getElementById("current-user-name").textContent = state.user.full_name;
    document.getElementById("current-user-attrs").innerHTML = `
      ${roleBadge(state.user.role, state.user.role_label)}
      ${attrBadge("вид работ", state.user.work_type, state.user.work_type_label)}
      ${attrBadge("район", state.user.district, state.user.district_label)}
    `;
    renderRoleBanner();
    document.getElementById("matrix-result-box").classList.add("hidden");
    await loadTickets();
    if (state.activeTab === "matrix") await loadMatrix();
    if (state.activeTab === "policies") await loadPolicies();
    if (state.activeTab === "audit") await loadAudit();
  }

  function renderRoleBanner() {
    const banner = document.getElementById("role-banner");
    const u = state.user;
    banner.className = `role-banner role-${u.role}`;
    if (u.role === "manager") {
      banner.innerHTML = `
        <div>
          <strong>Режим руководителя отдела.</strong>
          Вам доступен только <strong>просмотр</strong> всех заявок по виду работ
          «${esc(u.work_type_label)}» во всех районах (<code>district = *</code>).
          Кнопки изменения статуса и подтверждения показаны как недоступные.
        </div>
      `;
    } else if (u.role === "executor") {
      banner.innerHTML = `
        <div>
          <strong>Режим исполнителя отдела.</strong>
          Вы видите заявки по виду работ «${esc(u.work_type_label)}» в районе
          «${esc(u.district_label)}» и можете менять их статус (включая возврат).
          После подтверждения проверяющим заявка фиксируется.
        </div>
      `;
    } else {
      banner.innerHTML = `
        <div>
          <strong>Режим проверяющего.</strong>
          Вы видите только <strong>выполненные</strong> заявки любых видов работ
          (<code>work_type = *</code>) в районе «${esc(u.district_label)}» и можете их подтверждать.
          После подтверждения заявка покидает ваш список.
        </div>
      `;
    }
  }

  // --- Навигация ---

  async function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tabName);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `tab-${tabName}`);
    });
    await refreshCurrentView();
  }

  async function refreshCurrentView() {
    await loadTickets();
    if (state.activeTab === "matrix") await loadMatrix();
    if (state.activeTab === "policies") await loadPolicies();
    if (state.activeTab === "audit") await loadAudit();
  }

  // --- Вкладка 1: Заявки ---

  async function loadTickets() {
    const res = await api("/api/tickets");
    if (!res.ok) {
      if (res.status === 401) showLogin();
      return;
    }
    state.tickets = res.data.items;
    state.ticketsMeta = {
      visible_count: res.data.visible_count,
      total_count: res.data.total_count,
      hidden_count: res.data.hidden_count,
    };
    document.getElementById("tab-tickets-count").textContent = String(res.data.visible_count);
    renderTickets();
  }

  function renderTickets() {
    const fStatus = document.getElementById("filter-status").value;
    const fWork = document.getElementById("filter-work-type").value;
    const fDist = document.getElementById("filter-district").value;

    const filtered = state.tickets.filter((t) => {
      if (fStatus && t.status !== fStatus) return false;
      if (fWork && t.work_type !== fWork) return false;
      if (fDist && t.district !== fDist) return false;
      return true;
    });

    const statsEl = document.getElementById("tickets-stats");
    statsEl.textContent =
      `Показано: ${filtered.length} из ${state.ticketsMeta.visible_count} доступных ` +
      `(всего в БД: ${state.ticketsMeta.total_count}, скрыто политикой ABAC: ${state.ticketsMeta.hidden_count})`;

    const list = document.getElementById("tickets-list");
    if (filtered.length === 0) {
      list.innerHTML = `
        <div class="empty-state">
          <h3>Подходящих заявок нет</h3>
          <p>По вашим атрибутам и выбранным фильтрам доступных заявок сейчас нет. Откройте вкладку «Отладчик ABAC», чтобы увидеть, почему остальные заявки скрыты.</p>
        </div>
      `;
      return;
    }

    list.innerHTML = "";
    filtered.forEach((t) => {
      const card = document.createElement("article");
      card.className = "ticket-card";

      const actionButtonsHtml = ACTION_ORDER.map((act) => {
        const perm = t.permissions[act.key];
        const disabledAttr = perm.allowed ? "" : "disabled";
        const lockPrefix = perm.allowed ? "" : "🔒 ";
        return `
          <span class="action-btn-wrap" title="${esc(perm.reason)}">
            <button
              type="button"
              class="btn btn-sm ${act.cls}"
              data-ticket-id="${t.id}"
              data-action="${act.key}"
              ${disabledAttr}
            >${lockPrefix}${esc(act.label)}</button>
          </span>
        `;
      }).join("");

      card.innerHTML = `
        <div class="ticket-top">
          <div>
            <div class="ticket-title-row">
              <span class="ticket-id">#${t.id}</span>
              <h3 class="ticket-title">${esc(t.title)}</h3>
            </div>
          </div>
          <div class="ticket-meta">
            ${attrBadge("вид", t.work_type, t.work_type_label)}
            ${attrBadge("район", t.district, t.district_label)}
            ${statusBadge(t.status, t.status_label)}
          </div>
        </div>
        ${t.description ? `<p class="ticket-desc">${esc(t.description)}</p>` : ""}
        <div class="ticket-footer">
          <div class="ticket-actions">${actionButtonsHtml}</div>
          <div class="ticket-submeta">
            <span>Источник: ${esc(t.created_by)}</span>
            <button type="button" class="btn btn-ghost btn-sm" data-inspect-id="${t.id}">
              Разбор ABAC
            </button>
          </div>
        </div>
      `;

      card.querySelectorAll("button[data-action]").forEach((btn) => {
        btn.addEventListener("click", () => {
          performTicketAction(Number(btn.dataset.ticketId), btn.dataset.action);
        });
      });

      card.querySelector("button[data-inspect-id]").addEventListener("click", () => {
        openTicketAbacModal(t);
      });

      list.appendChild(card);
    });
  }

  async function performTicketAction(ticketId, action) {
    const res = await api(`/api/tickets/${ticketId}/action`, {
      method: "POST",
      body: JSON.stringify({ action }),
    });

    if (!res.ok) {
      if (res.status === 401) {
        showLogin();
        return;
      }
      const reason = extractErrorMessage(res.data, "Доступ запрещён.");
      showToast(`HTTP ${res.status}: ${reason}`, "error");
      if (res.status === 409) {
        await refreshCurrentView();
      }
      return;
    }

    const updated = res.data.item;
    if (!res.data.still_visible) {
      showToast(
        `Заявка #${ticketId} → «${updated.status_label}». Больше не отображается в вашем списке по политике ABAC.`,
        "success"
      );
    } else {
      showToast(
        `Заявка #${ticketId}: статус изменён на «${updated.status_label}».`,
        "success"
      );
    }
    await refreshCurrentView();
  }

  function openTicketAbacModal(ticket) {
    document.getElementById("ticket-abac-title").textContent =
      `Разбор ABAC — заявка #${ticket.id}`;
    const body = document.getElementById("ticket-abac-body");

    const rows = MATRIX_ACTIONS.map((actionKey) => {
      const p = ticket.permissions[actionKey];
      const pill = p.allowed
        ? `<span class="decision-pill decision-allow">ALLOW</span>`
        : `<span class="decision-pill decision-deny">DENY</span>`;
      return `
        <tr>
          <td><strong>${esc(p.action_label)}</strong><br /><code>${esc(actionKey)}</code></td>
          <td>${pill}</td>
          <td>${p.policy_id ? `<code>${esc(p.policy_id)}</code>` : "—"}</td>
          <td>${esc(p.reason)}</td>
        </tr>
      `;
    }).join("");

    body.innerHTML = `
      <p class="modal-hint">
        Субъект: <strong>${esc(state.user.full_name)}</strong>
        (${roleBadge(state.user.role, state.user.role_label)}
        ${attrBadge("вид работ", state.user.work_type, state.user.work_type_label)}
        ${attrBadge("район", state.user.district, state.user.district_label)})
      </p>
      <p class="modal-hint">
        Объект: <strong>#${ticket.id} ${esc(ticket.title)}</strong>
        (${attrBadge("вид", ticket.work_type, ticket.work_type_label)}
        ${attrBadge("район", ticket.district, ticket.district_label)}
        ${statusBadge(ticket.status, ticket.status_label)})
      </p>
      <div class="table-wrap card">
        <table class="data-table">
          <thead>
            <tr><th>Действие</th><th>Решение</th><th>Политика</th><th>Причина</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    `;
    openModal("modal-ticket-abac");
  }

  // --- Вкладка 2: Отладчик ABAC ---

  async function loadMatrix() {
    const res = await api("/api/debug/access-matrix");
    if (!res.ok) {
      if (res.status === 401) showLogin();
      return;
    }

    const tbody = document.getElementById("matrix-tbody");
    tbody.innerHTML = "";

    res.data.items.forEach((item) => {
      const tr = document.createElement("tr");
      const cells = MATRIX_ACTIONS.map((actionKey) => {
        const perm = item.permissions[actionKey];
        const cls = perm.allowed ? "decision-allow" : "decision-deny";
        const label = perm.allowed ? "ALLOW" : "DENY";
        return `
          <td>
            <button
              type="button"
              class="decision-pill ${cls}"
              title="${esc(perm.reason)}"
              data-matrix-ticket="${item.id}"
              data-matrix-action="${actionKey}"
            >${label}</button>
          </td>
        `;
      }).join("");

      tr.innerHTML = `
        <td><strong>#${item.id}</strong><br />${esc(item.title)}</td>
        <td>
          <div style="display:flex;flex-wrap:wrap;gap:4px;">
            ${attrBadge("вид", item.work_type, item.work_type_label)}
            ${attrBadge("район", item.district, item.district_label)}
            ${statusBadge(item.status, item.status_label)}
          </div>
        </td>
        ${cells}
      `;

      tr.querySelectorAll("button[data-matrix-action]").forEach((btn) => {
        btn.addEventListener("click", () => {
          testMatrixApiCall(
            Number(btn.dataset.matrixTicket),
            btn.dataset.matrixAction,
            item.permissions[btn.dataset.matrixAction]
          );
        });
      });

      tbody.appendChild(tr);
    });
  }

  async function testMatrixApiCall(ticketId, action, perm) {
    const box = document.getElementById("matrix-result-box");
    let res;
    let endpoint;
    let method;

    if (action === "view") {
      method = "GET";
      endpoint = `/api/tickets/${ticketId}`;
      res = await api(endpoint);
    } else {
      method = "POST";
      endpoint = `/api/tickets/${ticketId}/action`;
      res = await api(endpoint, {
        method: "POST",
        body: JSON.stringify({ action }),
      });
    }

    const statusClass = res.ok ? "status-ok" : "status-err";
    box.innerHTML = `
      <div class="api-result-header">
        <span>Реальный запрос к серверу: <strong>${method} ${esc(endpoint)}</strong> ${action !== "view" ? `(${esc(action)})` : ""}</span>
        <span class="${statusClass}">HTTP ${res.status}</span>
      </div>
      <div style="margin-bottom:6px;color:#94a3b8;">Ожидаемое решение ABAC: ${perm.allowed ? "ALLOW" : "DENY"} — ${esc(perm.reason)}</div>
      <pre>${esc(JSON.stringify(res.data, null, 2))}</pre>
    `;
    box.classList.remove("hidden");

    // Если запрос реально изменил статус — обновляем список и матрицу
    if (res.ok && action !== "view") {
      showToast(`Действие «${perm.action_label}» выполнено для заявки #${ticketId}.`, "success");
      await loadTickets();
      await loadMatrix();
    } else if (!res.ok) {
      showToast(`Сервер вернул HTTP ${res.status}: доступ заблокирован бэкендом.`, "error");
    }
  }

  // --- Вкладка 3: Политики ---

  async function loadPolicies() {
    const res = await api("/api/policies");
    if (!res.ok) {
      if (res.status === 401) showLogin();
      return;
    }

    const tbody = document.getElementById("policies-tbody");
    tbody.innerHTML = "";
    res.data.items.forEach((p) => {
      const tr = document.createElement("tr");
      const matches = [];
      if (p.match_work_type) matches.push("<code>subject.work_type == ticket.work_type</code> (или <code>*</code>)");
      if (p.match_district) matches.push("<code>subject.district == ticket.district</code> (или <code>*</code>)");
      tr.innerHTML = `
        <td><code>${esc(p.id)}</code></td>
        <td><strong>${esc(p.title)}</strong><br /><span style="color:var(--text-soft);">${esc(p.description)}</span></td>
        <td>${roleBadge(p.role, p.role_label)}</td>
        <td>${p.action_labels.map((a) => `<span class="badge badge-attr">${esc(a)}</span>`).join(" ")}</td>
        <td>${matches.join("<br />")}</td>
        <td>${p.allowed_status_labels.map((s) => `<span class="badge ${s.includes("*") ? "badge-wildcard" : "badge-attr"}">${esc(s)}</span>`).join(" ")}</td>
      `;
      tbody.appendChild(tr);
    });
  }

  // --- Вкладка 4: Журнал ---

  async function loadAudit() {
    const res = await api("/api/audit?limit=80");
    if (!res.ok) {
      if (res.status === 401) showLogin();
      return;
    }

    const tbody = document.getElementById("audit-tbody");
    tbody.innerHTML = "";

    if (res.data.items.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:var(--text-soft);padding:24px;">Журнал пока пуст. Попробуйте выполнить действие над заявкой или проверить доступ в «Отладчике ABAC».</td></tr>`;
      return;
    }

    res.data.items.forEach((entry) => {
      const tr = document.createElement("tr");
      const pill = entry.allowed
        ? `<span class="decision-pill decision-allow" style="cursor:default;">ALLOW</span>`
        : `<span class="decision-pill decision-deny" style="cursor:default;">DENY (403)</span>`;
      tr.innerHTML = `
        <td style="white-space:nowrap;color:var(--text-soft);">${esc(entry.created_at)}</td>
        <td><strong>${esc(entry.username)}</strong><br /><span style="font-size:11.5px;color:var(--text-soft);">${esc(entry.role_label)}</span></td>
        <td>${entry.ticket_id ? `#${entry.ticket_id}` : "—"}</td>
        <td>${esc(entry.action_label)}</td>
        <td>${pill}</td>
        <td>${entry.policy_id ? `<code>${esc(entry.policy_id)}</code> — ` : ""}${esc(entry.reason)}</td>
      `;
      tbody.appendChild(tr);
    });
  }

  init();
})();
