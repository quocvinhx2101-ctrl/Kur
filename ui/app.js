const appState = {
    token: localStorage.getItem("kur_token") || "",
    user: JSON.parse(localStorage.getItem("kur_user") || "null"),
    theme: localStorage.getItem("kur_theme") || "light",
    currentThreadId: localStorage.getItem("kur_thread_id") || null,
    chatSending: false,
    history: [],
    messages: [],
    admin: {
        health: null,
        healthExpanded: {},
        datasource: null,
        settings: null,
        models: [],
        semantic: "",
        links: [],
        activeTab: "health",
    },
};

const appRoot = document.getElementById("app");

function applyTheme(theme) {
    document.body.classList.toggle("theme-dark", theme === "dark");
}

function _chatScrollSnapshot() {
    const container = $(".chat-main-scroll");
    if (!container) return { has: false, stickToBottom: true, top: 0 };
    const distanceFromBottom = container.scrollHeight - container.clientHeight - container.scrollTop;
    return {
        has: true,
        stickToBottom: distanceFromBottom <= 80,
        top: container.scrollTop,
    };
}

function _chatScrollRestore(snapshot, forceBottom = false) {
    const container = $(".chat-main-scroll");
    if (!container) return;
    if (forceBottom || snapshot?.stickToBottom) {
        container.scrollTop = container.scrollHeight;
        return;
    }
    if (snapshot?.has) {
        container.scrollTop = snapshot.top;
    }
}

function renderChatWithScroll(forceBottom = false) {
    const snapshot = _chatScrollSnapshot();
    renderChat();
    _chatScrollRestore(snapshot, forceBottom);
}

function renderDatasourceTab() {
    const source = appState.admin.datasource || {};
    const catalogs = source.available_catalogs || [];
    const schemas = source.available_schemas || [];
    const tables = source.sample_tables || [];
    return `
        <div class="settings-card settings-wide">
            <div class="settings-head">
                <h3>Datasource Overview</h3>
                <p>Inventory nhanh của datasource đang cấu hình trong Trino.</p>
            </div>
            <div class="datasource-kpis">
                <div class="kpi-card"><span>Status</span><strong>${escapeHtml(source.status || "unknown")}</strong></div>
                <div class="kpi-card"><span>Active Catalog</span><strong>${escapeHtml(source.active_catalog || "-")}</strong></div>
                <div class="kpi-card"><span>Active Schema</span><strong>${escapeHtml(source.active_schema || "-")}</strong></div>
                <div class="kpi-card"><span>Tables</span><strong>${escapeHtml(source.table_count ?? 0)}</strong></div>
            </div>
            ${source.error ? `<div class="error-text">${escapeHtml(source.error)}</div>` : ""}
        </div>
        <div class="grid-cards">
            <div class="admin-card">
                <div class="card-title">Catalogs</div>
                <pre>${escapeHtml(catalogs.join("\n") || "No catalogs")}</pre>
            </div>
            <div class="admin-card">
                <div class="card-title">Schemas</div>
                <pre>${escapeHtml(schemas.join("\n") || "No schemas")}</pre>
            </div>
            <div class="admin-card">
                <div class="card-title">Sample Tables</div>
                <pre>${escapeHtml(tables.join("\n") || "No tables")}</pre>
            </div>
        </div>
    `;
}

function setTheme(theme) {
    appState.theme = theme === "dark" ? "dark" : "light";
    localStorage.setItem("kur_theme", appState.theme);
    applyTheme(appState.theme);
}

function toggleTheme() {
    setTheme(appState.theme === "dark" ? "light" : "dark");
    renderApp();
}

function $(selector, root = document) {
    return root.querySelector(selector);
}

function escapeHtml(input) {
    return String(input || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function setAuth(token, user) {
    appState.token = token;
    appState.user = user;
    localStorage.setItem("kur_token", token);
    localStorage.setItem("kur_user", JSON.stringify(user));
}

function clearAuth() {
    appState.token = "";
    appState.user = null;
    appState.currentThreadId = null;
    appState.history = [];
    appState.messages = [];
    localStorage.removeItem("kur_token");
    localStorage.removeItem("kur_user");
    localStorage.removeItem("kur_thread_id");
}

function setCurrentThreadId(threadId) {
    appState.currentThreadId = threadId;
    if (threadId) {
        localStorage.setItem("kur_thread_id", threadId);
    } else {
        localStorage.removeItem("kur_thread_id");
    }
}

async function apiFetch(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (appState.token) headers.Authorization = `Bearer ${appState.token}`;
    const response = await fetch(path, { ...options, headers });
    if (!response.ok) {
        let detail = response.statusText;
        try {
            const payload = await response.json();
            detail = payload.detail || payload.error || detail;
        } catch {
            // ignore
        }
        throw new Error(detail);
    }
    return response;
}

async function apiJson(path, options = {}) {
    const response = await apiFetch(path, options);
    return response.json();
}

function navigate(path) {
    history.pushState({}, "", path);
    renderApp();
}

window.addEventListener("popstate", () => renderApp());

function guardRoute(pathname) {
    if (!appState.user && pathname !== "/login") {
        navigate("/login");
        return false;
    }
    if (appState.user && pathname === "/login") {
        navigate(appState.user.role === "ADMIN" ? "/admin" : "/chat");
        return false;
    }
    if (appState.user?.role === "USER" && pathname.startsWith("/admin")) {
        navigate("/chat");
        return false;
    }
    if (appState.user && pathname === "/") {
        navigate(appState.user.role === "ADMIN" ? "/admin" : "/chat");
        return false;
    }
    return true;
}

async function loginSubmit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const username = $("#username", form).value.trim();
    const password = $("#password", form).value.trim();
    const errorEl = $("#loginError", form);
    errorEl.textContent = "";
    try {
        const payload = await apiJson("/api/auth/login", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ username, password }),
        });
        setAuth(payload.access_token, { user_id: payload.user_id, username: payload.username, role: payload.role });
        navigate(payload.role === "ADMIN" ? "/admin" : "/chat");
    } catch (error) {
        errorEl.textContent = error.message;
    }
}

function renderLogin() {
    appRoot.innerHTML = `
        <div class="login-shell">
            <div class="login-layout">
                <section class="login-showcase">
                    <div class="brand">Kur Platform</div>
                    <h1>Analytics Control, Built for Teams</h1>
                    <p>Ultra-clean workspace cho analysts và control portal cho operators trên cùng một nền tảng.</p>
                    <div class="role-grid">
                        <div class="role-card">
                            <strong>USER Workspace</strong>
                            <span>Hỏi dữ liệu tự nhiên, review SQL, approve execute an toàn.</span>
                        </div>
                        <div class="role-card">
                            <strong>ADMIN Portal</strong>
                            <span>Quản trị datasource, health, model routing, semantic metadata.</span>
                        </div>
                    </div>
                </section>
                <section class="login-card">
                    <h2>Sign in</h2>
                    <p>USER vào workspace chat, ADMIN vào control portal.</p>
                    <form id="loginForm" class="login-form">
                        <label>Username</label>
                        <input id="username" type="text" autocomplete="username" placeholder="Nhập username" />
                        <label>Password</label>
                        <input id="password" type="password" autocomplete="current-password" placeholder="Nhập password" />
                        <button type="submit" class="btn-primary">Sign in</button>
                        <div class="error-text" id="loginError"></div>
                    </form>
                </section>
            </div>
        </div>
    `;
    $("#loginForm").addEventListener("submit", loginSubmit);
}

function renderThinkingLabel(text) {
    return `
        <div class="thinking-row">
            <span class="thinking-text">${escapeHtml(text || "Thinking...")}</span>
            <span class="thinking-dots"><i></i><i></i><i></i></span>
        </div>
    `;
}

function renderMessage(message) {
    const role = message.role === "user" ? "user" : "assistant";
    const metadata = message.metadata || {};
    const isThinking = role === "assistant" && metadata.thinking;
    const actionStatus = metadata.pending_status || "";
    const warningBanner = metadata.policy_warning
        ? `<div class="policy-warning">${escapeHtml(metadata.policy_warning)}</div>`
        : "";
    const sql = metadata.sql
        ? `
        <details class="sql-card" open>
            <summary class="sql-summary">
                <span>SQL Query</span>
                <button class="copy-btn" data-sql="${encodeURIComponent(metadata.sql)}">Copy</button>
            </summary>
            <div class="sql-code">${escapeHtml(metadata.sql)}</div>
        </details>
        `
        : "";
    const actions = metadata.request_id && !actionStatus
        ? `
        <div class="approval-actions">
            <button class="btn-primary" data-approve="${metadata.request_id}">${metadata.requires_elevated_approval ? "Approve (Elevated)" : "Approve"}</button>
            <button class="btn-secondary" data-skip="${metadata.request_id}">Skip</button>
        </div>`
        : "";
    const table = metadata.columns && metadata.data
        ? renderDataTable(metadata.columns, metadata.data)
        : "";
    return `
        <div class="message ${role}">
            <div class="message-content">
                <div class="message-body">
                    <div class="assistant-text">${isThinking ? renderThinkingLabel(message.content) : renderMarkdown(message.content)}</div>
                    ${warningBanner}
                    ${sql}
                    ${table}
                    ${actions}
                </div>
            </div>
        </div>
    `;
}

function clearPendingActions(requestId, status) {
    const target = appState.messages.find((item) => item.metadata?.request_id === requestId);
    if (!target) return;
    target.metadata.request_id = null;
    target.metadata.pending_status = status || "resolved";
}

function renderMarkdown(text) {
    return escapeHtml(text).replace(/\n/g, "<br>");
}

function renderDataTable(columns, rows) {
    const limited = rows.slice(0, 100);
    return `
        <div class="data-table-wrapper">
            <div class="data-table-header">
                <span>Kết quả</span>
                <button class="btn-secondary small-btn" data-export="csv">Export CSV</button>
            </div>
            <div class="data-table-scroll">
                <table class="data-table">
                    <thead><tr>${columns.map((column) => `<th>${escapeHtml(column)}</th>`).join("")}</tr></thead>
                    <tbody>
                        ${limited.map((row) => `<tr>${columns.map((column) => `<td>${escapeHtml(row[column])}</td>`).join("")}</tr>`).join("")}
                    </tbody>
                </table>
            </div>
        </div>
    `;
}

async function loadHistory() {
    const payload = await apiJson("/api/chat/history");
    appState.history = payload.items || [];
}

async function loadThread(threadId) {
    const payload = await apiJson(`/api/chat/history/${threadId}`);
    appState.messages = payload.items || [];
    setCurrentThreadId(threadId);
    await refreshPendingStatuses();
    renderChatWithScroll(true);
}

async function refreshPendingStatuses() {
    const requestIds = [...new Set(appState.messages.map((item) => item.metadata?.request_id).filter(Boolean))];
    if (!requestIds.length) return;
    await Promise.all(
        requestIds.map(async (requestId) => {
            try {
                const payload = await apiJson(`/api/chat/pending/${requestId}`);
                if (payload.status && payload.status !== "pending") {
                    clearPendingActions(requestId, payload.status);
                }
            } catch {
                clearPendingActions(requestId, "resolved");
            }
        })
    );
}

function addLocalMessage(role, content, metadata = {}) {
    appState.messages.push({ role, content, metadata });
    renderChatWithScroll(true);
}

async function parseEventStream(response, handlers) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split("\n\n");
        buffer = chunks.pop() || "";
        for (const chunk of chunks) {
            const lines = chunk.split("\n");
            let eventName = "message";
            let data = {};
            for (const line of lines) {
                if (line.startsWith("event: ")) eventName = line.replace("event: ", "");
                if (line.startsWith("data: ")) data = JSON.parse(line.replace("data: ", ""));
            }
            if (handlers[eventName]) handlers[eventName](data);
        }
    }
}

async function streamAsk(question) {
    addLocalMessage("user", question);
    const assistantIndex = appState.messages.push({ role: "assistant", content: "Thinking...", metadata: { thinking: true } }) - 1;
    renderChatWithScroll(true);
    const response = await apiFetch("/api/chat/ask/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, thread_id: appState.currentThreadId }),
    });
    await parseEventStream(response, {
        stage: (data) => {
            appState.messages[assistantIndex] = { role: "assistant", content: data.message || "Analyzing request...", metadata: { thinking: true } };
            if (data.thread_id) setCurrentThreadId(data.thread_id);
            renderChatWithScroll();
        },
        llm: (data) => {
            appState.messages[assistantIndex] = { role: "assistant", content: data.message || "Running LLM...", metadata: { thinking: true } };
            if (data.thread_id) setCurrentThreadId(data.thread_id);
            renderChatWithScroll();
        },
        tool_call: (data) => {
            appState.messages[assistantIndex] = { role: "assistant", content: data.message || "Calling tools...", metadata: { thinking: true } };
            if (data.thread_id) setCurrentThreadId(data.thread_id);
            renderChatWithScroll();
        },
        sql_validation: (data) => {
            appState.messages[assistantIndex] = { role: "assistant", content: data.message || "Validating SQL...", metadata: { thinking: true } };
            if (data.thread_id) setCurrentThreadId(data.thread_id);
            renderChatWithScroll();
        },
        clarification: (data) => {
            setCurrentThreadId(data.thread_id);
            appState.messages[assistantIndex] = { role: "assistant", content: data.question, metadata: { thinking: false } };
            renderChatWithScroll();
        },
        prepared: (data) => {
            setCurrentThreadId(data.thread_id);
            appState.messages[assistantIndex] = {
                role: "assistant",
                content: data.answer,
                metadata: {
                    sql: data.sql,
                    request_id: data.request_id,
                    requires_elevated_approval: Boolean(data.requires_elevated_approval),
                    policy_warning: data.policy_warning || "",
                    sensitive_columns: data.sensitive_columns || [],
                    thinking: false,
                },
            };
            renderChatWithScroll();
        },
        done: (data) => {
            setCurrentThreadId(data.thread_id);
            appState.messages[assistantIndex] = { role: "assistant", content: data.answer || "", metadata: { thinking: false } };
            renderChatWithScroll();
        },
    });
    await loadHistory();
    renderChatWithScroll(true);
}

async function streamExecute(requestId) {
    const assistantIndex = appState.messages.push({ role: "assistant", content: "Đang chạy query...", metadata: { thinking: true } }) - 1;
    renderChatWithScroll(true);
    clearPendingActions(requestId, "running");
    renderChatWithScroll();
    const response = await apiFetch("/api/chat/execute/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request_id: requestId }),
    });
    let answerText = "";
    let finalResult = null;
    await parseEventStream(response, {
        stage: (data) => {
            appState.messages[assistantIndex] = { role: "assistant", content: data.message, metadata: { thinking: true } };
            renderChatWithScroll();
        },
        llm: (data) => {
            appState.messages[assistantIndex] = { role: "assistant", content: data.message || "Running LLM...", metadata: { thinking: true } };
            renderChatWithScroll();
        },
        tool_call: (data) => {
            appState.messages[assistantIndex] = { role: "assistant", content: data.message || "Calling tools...", metadata: { thinking: true } };
            renderChatWithScroll();
        },
        answer_chunk: (data) => {
            answerText += data.chunk || "";
            appState.messages[assistantIndex] = { role: "assistant", content: answerText, metadata: { thinking: false } };
            renderChatWithScroll();
        },
        result: (data) => {
            finalResult = data;
            appState.messages[assistantIndex] = {
                role: "assistant",
                content: data.answer || answerText,
                metadata: { sql: data.sql, data: data.data || [], columns: data.columns || [], thinking: false },
            };
            clearPendingActions(requestId, "executed");
            renderChatWithScroll();
        },
        error: (data) => {
            appState.messages[assistantIndex] = { role: "assistant", content: data.message || "Execute failed", metadata: { thinking: false } };
            clearPendingActions(requestId, "failed");
            renderChatWithScroll();
        },
    });
    await loadHistory();
    if (finalResult?.thread_id) setCurrentThreadId(finalResult.thread_id);
    renderChatWithScroll(true);
}

async function skipPending(requestId) {
    await apiJson(`/api/chat/pending/${requestId}/skip`, { method: "POST" });
    clearPendingActions(requestId, "skipped");
    renderChatWithScroll();
}

function exportCurrentTable() {
    const candidate = [...appState.messages].reverse().find((item) => item.metadata?.data && item.metadata?.columns);
    if (!candidate) return;
    const { columns, data } = candidate.metadata;
    const lines = [columns.join(",")];
    data.forEach((row) => {
        lines.push(columns.map((column) => JSON.stringify(row[column] ?? "")).join(","));
    });
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "kur-export.csv";
    link.click();
}

function bindChatActions() {
    const submitQuestion = async () => {
        const input = $("#questionInput");
        const submitBtn = $("#chatSendBtn");
        if (!input || appState.chatSending) return;
        const question = input.value.trim();
        if (!question) return;

        appState.chatSending = true;
        input.disabled = true;
        if (submitBtn) submitBtn.disabled = true;
        input.value = "";
        try {
            await streamAsk(question);
        } catch (error) {
            addLocalMessage("assistant", `Ask failed: ${error.message || error}`);
        } finally {
            appState.chatSending = false;
            renderChatWithScroll();
            const activeInput = $("#questionInput");
            const activeSubmitBtn = $("#chatSendBtn");
            if (activeInput) {
                activeInput.disabled = false;
                activeInput.focus();
            }
            if (activeSubmitBtn) activeSubmitBtn.disabled = false;
        }
    };

    $("#chatComposer")?.addEventListener("submit", async (event) => {
        event.preventDefault();
        await submitQuestion();
    });

    refreshPendingStatuses().catch(() => {
        // ignore
    });

    document.querySelectorAll("[data-thread]").forEach((button) => {
        button.onclick = () => loadThread(button.dataset.thread);
    });
    document.querySelectorAll("[data-approve]").forEach((button) => {
        button.onclick = () => streamExecute(button.dataset.approve);
    });
    document.querySelectorAll("[data-skip]").forEach((button) => {
        button.onclick = () => skipPending(button.dataset.skip);
    });
    document.querySelectorAll("[data-export='csv']").forEach((button) => {
        button.onclick = exportCurrentTable;
    });
    document.querySelectorAll("[data-sql]").forEach((button) => {
        button.onclick = () => navigator.clipboard.writeText(decodeURIComponent(button.dataset.sql || ""));
    });
    $("#newChatBtn")?.addEventListener("click", () => {
        setCurrentThreadId(null);
        appState.messages = [];
        renderChatWithScroll(true);
    });
    $("#questionInput")?.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            submitQuestion();
        }
    });
    $("#logoutBtn")?.addEventListener("click", () => {
        clearAuth();
        navigate("/login");
    });
}

function renderChat() {
    const roleLabel = appState.user?.role === "ADMIN" ? "Admin" : "User";
    const roleHint = appState.user?.role === "ADMIN" ? "Admin in Chat" : "User Workspace";
    const classifyHistoryBucket = (input) => {
        if (!input) return "earlier";
        const date = new Date(input);
        if (Number.isNaN(date.getTime())) return "earlier";
        const now = new Date();
        const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
        const yesterday = today - 86400000;
        const target = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
        if (target === today) return "today";
        if (target === yesterday) return "yesterday";
        return "earlier";
    };

    const formatUpdatedAt = (input) => {
        if (!input) return "";
        const date = new Date(input);
        if (Number.isNaN(date.getTime())) return "";
        return date.toLocaleString("vi-VN", {
            day: "2-digit",
            month: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
        });
    };

    const buckets = { today: [], yesterday: [], earlier: [] };
    appState.history.forEach((item) => {
        buckets[classifyHistoryBucket(item.updated_at)].push(item);
    });

    const renderHistoryItems = (items) => items
        .map((item) => `
            <button class="history-item ${appState.currentThreadId === item.thread_id ? "active" : ""}" data-thread="${item.thread_id}">
                <span class="history-title">${escapeHtml(item.title || "New chat")}</span>
                <span class="history-meta">${escapeHtml(formatUpdatedAt(item.updated_at) || "")}</span>
            </button>`)
        .join("");

    const renderBucket = (label, items) => {
        if (!items.length) return "";
        return `
            <div class="history-group">
                <div class="history-group-label">${escapeHtml(label)}</div>
                ${renderHistoryItems(items)}
            </div>`;
    };

    const historyHtml = [
        renderBucket("Today", buckets.today),
        renderBucket("Yesterday", buckets.yesterday),
        renderBucket("Earlier", buckets.earlier),
    ].join("");
    const messagesHtml = appState.messages.length
        ? appState.messages.map(renderMessage).join("")
        : `
        <div class="welcome-panel">
            <h2>Hỏi dữ liệu theo ngôn ngữ tự nhiên</h2>
            <p>Kur giúp bạn đi từ câu hỏi kinh doanh sang SQL an toàn, có kiểm soát execute.</p>
            <div class="quick-hints">
                <button class="btn-secondary small-btn" data-prompt="Doanh thu theo tháng trong 12 tháng gần nhất là bao nhiêu?">Doanh thu 12 tháng</button>
                <button class="btn-secondary small-btn" data-prompt="Top 10 sản phẩm theo lợi nhuận tuần này">Top sản phẩm lợi nhuận</button>
                <button class="btn-secondary small-btn" data-prompt="Tỷ lệ hoàn trả đơn hàng theo kênh bán hàng">Tỷ lệ hoàn trả theo kênh</button>
            </div>
        </div>`;
    appRoot.innerHTML = `
        <div class="shell">
            <aside class="sidebar user-sidebar">
                <div class="sidebar-top">
                    <div class="brand">Kur User</div>
                    <div class="role-pill">${escapeHtml(roleLabel)}</div>
                    <div class="sidebar-kpi">${escapeHtml(roleHint)}</div>
                    <div class="sidebar-kpi">${escapeHtml(String(appState.history.length || 0))} cuộc hội thoại</div>
                    <button id="newChatBtn" class="btn-primary full-btn">New Chat</button>
                </div>
                <div class="sidebar-section">
                    <div class="section-title">History</div>
                    <div class="history-list">${historyHtml || "<div class='muted'>Chưa có hội thoại gần đây</div>"}</div>
                </div>
                <div class="sidebar-footer">
                    <div class="muted">${escapeHtml(appState.user?.username || "")}</div>
                    <button id="logoutBtn" class="btn-secondary full-btn">Logout</button>
                </div>
            </aside>
            <main class="chat-main">
                <header class="chat-header">
                    <div>
                        <div class="header-title">User Workspace</div>
                        <div class="header-subtitle">Zero-configuration analytics assistant with approval-first execution</div>
                    </div>
                </header>
                <div class="chat-main-scroll">${messagesHtml}</div>
                <form id="chatComposer" class="composer">
                    <textarea id="questionInput" placeholder="Hỏi về dữ liệu..." rows="2" ${appState.chatSending ? "disabled" : ""}></textarea>
                    <button id="chatSendBtn" class="btn-primary" type="submit" ${appState.chatSending ? "disabled" : ""}>${appState.chatSending ? "Sending..." : "Send"}</button>
                </form>
            </main>
        </div>
    `;
    bindChatActions();
    document.querySelectorAll("[data-prompt]").forEach((button) => {
        button.onclick = () => {
            const input = $("#questionInput");
            if (!input) return;
            input.value = button.dataset.prompt || "";
            input.focus();
        };
    });
    if (window.lucide?.createIcons) window.lucide.createIcons();
}

async function loadAdminData() {
    const [health, datasource, settings, models, semantic, links] = await Promise.all([
        apiJson("/api/admin/health"),
        apiJson("/api/admin/datasource/overview"),
        apiJson("/api/admin/settings"),
        apiJson("/api/admin/ollama/models"),
        apiJson("/api/admin/semantic/load"),
        apiJson("/api/admin/external-links"),
    ]);
    appState.admin.health = health;
    appState.admin.datasource = datasource;
    appState.admin.settings = settings;
    appState.admin.models = models.items || [];
    appState.admin.semantic = semantic.content || "";
    appState.admin.links = links.items || [];
}

function renderHealthTab() {
    const services = appState.admin.health?.services || {};
    const compactFields = {
        trino: ["host", "catalog", "schema", "probe"],
        gravitino_mcp: ["url"],
        ollama: ["url"],
        sqlite: ["path"],
        llm_runtime: ["mode", "status"],
    };
    return `
        <div class="action-row" style="margin-bottom: 12px;">
            <button id="refreshHealthBtn" class="btn-secondary">Refresh Health</button>
        </div>
        <div class="grid-cards">
            ${Object.entries(services).map(([name, data]) => `
                <div class="admin-card">
                    <div class="health-card-head">
                        <div>
                            <div class="card-title">${escapeHtml(name)}</div>
                            <div class="status-pill ${data.status === "healthy" || data.status === "configured" ? "ok" : "warn"}">${escapeHtml(data.status)}</div>
                        </div>
                        <button type="button" class="btn-secondary small-btn" data-health-toggle="${escapeHtml(name)}">${appState.admin.healthExpanded?.[name] ? "Collapse" : "Expand"}</button>
                    </div>
                    <div class="health-summary">
                        ${(compactFields[name] || []).map((field) => `<div><span class="muted">${escapeHtml(field)}:</span> ${escapeHtml(data[field] ?? "-")}</div>`).join("")}
                    </div>
                    <pre class="health-detail ${appState.admin.healthExpanded?.[name] ? "open" : ""}">${escapeHtml(JSON.stringify(data, null, 2))}</pre>
                </div>`).join("")}
        </div>
    `;
}

function renderSettingsTab() {
    const settings = appState.admin.settings || {};
    const models = appState.admin.models || [];
    const modelOptions = models.map((model) => `<option value="${escapeHtml(model)}">${escapeHtml(model)}</option>`).join("");
    const openaiModelOptions = [
        "gpt-4o",
        "gpt-4o-mini",
        "gpt-4.1",
        "gpt-4.1-mini",
        "o4-mini",
    ]
        .map((model) => `<option value="${escapeHtml(model)}">${escapeHtml(model)}</option>`)
        .join("");
    const anthropicModelOptions = [
        "claude-3-5-sonnet-latest",
        "claude-3-5-haiku-latest",
        "claude-3-7-sonnet-latest",
    ]
        .map((model) => `<option value="${escapeHtml(model)}">${escapeHtml(model)}</option>`)
        .join("");
    const geminiModelOptions = [
        "gemini-1.5-pro",
        "gemini-1.5-flash",
        "gemini-2.0-flash",
    ]
        .map((model) => `<option value="${escapeHtml(model)}">${escapeHtml(model)}</option>`)
        .join("");
    const groqModelOptions = [
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "mixtral-8x7b-32768",
        "gemma2-9b-it",
        "llama-3.2-1b-preview",
        "llama-3.2-3b-preview",
        "llama-3.2-11b-vision-preview",
        "llama-3.2-90b-vision-preview",
    ]
        .map((model) => `<option value="${escapeHtml(model)}">${escapeHtml(model)}</option>`)
        .join("");
    const providerOptions = [
        ["ollama", "Ollama"],
        ["openai", "OpenAI"],
        ["anthropic", "Anthropic"],
        ["gemini", "Gemini"],
        ["groq", "Groq"],
    ];
    const mode = settings.llm_mode || "advanced";
    const providerSelect = (name, value) => `
        <select name="${name}" class="admin-input provider-select" data-provider-for="${name.replace("_provider", "")}">
            ${providerOptions.map(([key, label]) => `<option value="${key}" ${value === key ? "selected" : ""}>${label}</option>`).join("")}
        </select>
    `;
    return `
        <form id="adminSettingsForm" class="admin-settings-form">
            <section class="settings-card settings-wide">
                <div class="settings-head">
                    <h3>LLM Routing Mode</h3>
                    <p>Chọn 1 mode rõ ràng để tránh nhầm cấu hình runtime.</p>
                </div>
                <div class="mode-switch">
                    <label><input type="radio" name="llm_mode" value="unified" ${mode === "unified" ? "checked" : ""}/> Unified (1 provider/model cho cả 3 nodes)</label>
                    <label><input type="radio" name="llm_mode" value="advanced" ${mode !== "unified" ? "checked" : ""}/> Advanced (mỗi node provider/model riêng)</label>
                </div>
            </section>
            <div class="settings-grid">
                <section class="settings-card">
                    <div class="settings-head">
                        <h3>Global API Keys</h3>
                        <p>Dùng chung cho mọi node, không nhập lặp lại.</p>
                    </div>
                    <label>OpenAI API Key</label>
                    <div class="input-with-action">
                        <input id="openaiApiKey" name="openai_api_key" class="admin-input" type="password" placeholder="sk-..." value="${escapeHtml(settings.openai_api_key || "")}" />
                        <button type="button" class="btn-icon" data-toggle-password="openaiApiKey">👁</button>
                    </div>
                    <label>Anthropic API Key</label>
                    <div class="input-with-action">
                        <input id="anthropicApiKey" name="anthropic_api_key" class="admin-input" type="password" placeholder="sk-ant-..." value="${escapeHtml(settings.anthropic_api_key || "")}" />
                        <button type="button" class="btn-icon" data-toggle-password="anthropicApiKey">👁</button>
                    </div>
                    <label>Gemini API Key</label>
                    <div class="input-with-action">
                        <input id="geminiApiKey" name="gemini_api_key" class="admin-input" type="password" placeholder="AIza..." value="${escapeHtml(settings.gemini_api_key || "")}" />
                        <button type="button" class="btn-icon" data-toggle-password="geminiApiKey">👁</button>
                    </div>
                    <label>Groq API Key</label>
                    <div class="input-with-action">
                        <input id="groqApiKey" name="groq_api_key" class="admin-input" type="password" placeholder="gsk_..." value="${escapeHtml(settings.groq_api_key || "")}" />
                        <button type="button" class="btn-icon" data-toggle-password="groqApiKey">👁</button>
                    </div>
                    <label>Ollama Base URL</label>
                    <input name="ollama_url" class="admin-input" value="${escapeHtml(settings.ollama_url || "")}" placeholder="http://ollama:11434" />
                </section>

                <section class="settings-card mode-unified ${mode === "unified" ? "" : "hidden"}">
                    <div class="settings-head">
                        <h3>Unified Runtime</h3>
                        <p>Một provider/model cho Orchestrator, Generator, Judge.</p>
                    </div>
                    <label>Provider</label>
                    ${providerSelect("unified_provider", settings.unified_provider || "ollama")}
                    <label>Model</label>
                    <input name="unified_model" class="admin-input model-input" data-model-for="unified" value="${escapeHtml(settings.unified_model || "")}" list="all-model-options" placeholder="qwen2.5-coder:7b" />
                </section>

                <section class="settings-card mode-advanced ${mode === "unified" ? "hidden" : ""}">
                    <div class="settings-head">
                        <h3>Orchestrator Settings</h3>
                        <p>Node điều phối workflow và gọi tools.</p>
                    </div>
                    <label>Provider</label>
                    ${providerSelect("orchestrator_provider", settings.orchestrator_provider || "ollama")}
                    <label>Model</label>
                    <input name="orchestrator_model" class="admin-input model-input" data-model-for="orchestrator" value="${escapeHtml(settings.orchestrator_model || "")}" list="all-model-options" placeholder="qwen2.5:3b" />
                </section>

                <section class="settings-card mode-advanced ${mode === "unified" ? "hidden" : ""}">
                    <div class="settings-head">
                        <h3>Generator Settings</h3>
                        <p>Node tạo SQL candidate trước approval.</p>
                    </div>
                    <label>Provider</label>
                    ${providerSelect("generator_provider", settings.generator_provider || "ollama")}
                    <label>Model</label>
                    <input name="generator_model" class="admin-input model-input" data-model-for="generator" value="${escapeHtml(settings.generator_model || "")}" list="all-model-options" placeholder="qwen2.5-coder:7b" />
                </section>

                <section class="settings-card mode-advanced ${mode === "unified" ? "hidden" : ""}">
                    <div class="settings-head">
                        <h3>Judge Settings</h3>
                        <p>Node đánh giá và tóm tắt kết quả execute.</p>
                    </div>
                    <label>Provider</label>
                    ${providerSelect("judge_provider", settings.judge_provider || "ollama")}
                    <label>Model</label>
                    <input name="judge_model" class="admin-input model-input" data-model-for="judge" value="${escapeHtml(settings.judge_model || "")}" list="all-model-options" placeholder="qwen2.5:1.5b" />
                </section>
            </div>

            <section class="settings-card settings-wide">
                <div class="settings-head">
                    <h3>Platform Runtime</h3>
                    <p>Thông số engine, metadata và observability.</p>
                </div>
                <div class="settings-inline-grid">
                    <div><label>Trino Host</label><input name="trino_host" class="admin-input" value="${escapeHtml(settings.trino_host || "")}" /></div>
                    <div><label>Trino Port</label><input name="trino_port" class="admin-input" value="${escapeHtml(settings.trino_port || "")}" /></div>
                    <div><label>Trino Catalog</label><input name="trino_catalog" class="admin-input" value="${escapeHtml(settings.trino_catalog || "")}" /></div>
                    <div><label>Trino Schema</label><input name="trino_schema" class="admin-input" value="${escapeHtml(settings.trino_schema || "")}" /></div>
                    <div><label>Trino User</label><input name="trino_user" class="admin-input" value="${escapeHtml(settings.trino_user || "")}" /></div>
                    <div><label>Trino HTTP Scheme</label><input name="trino_http_scheme" class="admin-input" value="${escapeHtml(settings.trino_http_scheme || "")}" /></div>
                    <div><label>Gravitino API URL</label><input name="gravitino_url" class="admin-input" value="${escapeHtml(settings.gravitino_url || "")}" /></div>
                    <div><label>Gravitino MCP URL</label><input name="gravitino_mcp_url" class="admin-input" value="${escapeHtml(settings.gravitino_mcp_url || "")}" /></div>
                    <div><label>Gravitino UI URL</label><input name="gravitino_ui_url" class="admin-input" value="${escapeHtml(settings.gravitino_ui_url || "")}" /></div>
                    <div><label>Phoenix UI URL</label><input name="phoenix_ui_url" class="admin-input" value="${escapeHtml(settings.phoenix_ui_url || "")}" /></div>
                    <div><label>Trino UI URL</label><input name="trino_ui_url" class="admin-input" value="${escapeHtml(settings.trino_ui_url || "")}" /></div>
                    <div><label>Query Timeout</label><input name="query_timeout" class="admin-input" value="${escapeHtml(settings.query_timeout || "")}" /></div>
                    <div><label>Query Retry</label><input name="query_retry" class="admin-input" value="${escapeHtml(settings.query_retry || "")}" /></div>
                    <div><label>Max Rows</label><input name="max_rows" class="admin-input" value="${escapeHtml(settings.max_rows || "")}" /></div>
                    <div><label>Pending TTL</label><input name="pending_ttl_seconds" class="admin-input" value="${escapeHtml(settings.pending_ttl_seconds || "")}" /></div>
                    <div><label>LLM Timeout</label><input name="llm_timeout_seconds" class="admin-input" value="${escapeHtml(settings.llm_timeout_seconds || "")}" /></div>
                    <div><label>Language</label><input name="language" class="admin-input" value="${escapeHtml(settings.language || "vi")}" /></div>
                </div>
            </section>

            <div class="settings-actions">
                <button class="btn-primary" type="submit">Save Settings</button>
            </div>

            <datalist id="all-model-options">${modelOptions}${openaiModelOptions}${anthropicModelOptions}${geminiModelOptions}${groqModelOptions}</datalist>
            <datalist id="openai-model-options">${openaiModelOptions}</datalist>
            <datalist id="anthropic-model-options">${anthropicModelOptions}</datalist>
            <datalist id="gemini-model-options">${geminiModelOptions}</datalist>
            <datalist id="groq-model-options">${groqModelOptions}</datalist>
        </form>
    `;
}

function syncLlmModeForm() {
    const mode = document.querySelector("input[name='llm_mode']:checked")?.value || "advanced";
    document.querySelectorAll(".mode-unified").forEach((node) => node.classList.toggle("hidden", mode !== "unified"));
    document.querySelectorAll(".mode-advanced").forEach((node) => node.classList.toggle("hidden", mode === "unified"));
}

function syncModelInputsByProvider() {
    const providerToList = {
        openai: "openai-model-options",
        anthropic: "anthropic-model-options",
        gemini: "gemini-model-options",
        groq: "groq-model-options",
        ollama: "all-model-options",
    };
    document.querySelectorAll(".provider-select").forEach((select) => {
        const target = select.dataset.providerFor;
        if (!target) return;
        const modelInput = document.querySelector(`[data-model-for='${target}']`);
        if (!modelInput) return;
        modelInput.setAttribute("list", providerToList[select.value] || "all-model-options");
    });
}

function renderSemanticTab() {
    return `
        <div class="admin-form">
            <textarea id="semanticEditor" class="semantic-editor">${escapeHtml(appState.admin.semantic || "")}</textarea>
            <div class="action-row">
                <button id="saveSemanticBtn" class="btn-primary">Save</button>
                <button id="reloadSemanticBtn" class="btn-secondary">Reload Metadata</button>
            </div>
        </div>
    `;
}

function renderLinksTab() {
    return `
        <div class="grid-cards">
            ${appState.admin.links.map((item) => `
                <a class="admin-card external-card" href="${escapeHtml(item.url)}" target="_blank" rel="noopener">
                    <div class="card-title">${escapeHtml(item.label)}</div>
                    <div class="muted">${escapeHtml(item.url)}</div>
                </a>
            `).join("")}
        </div>
    `;
}

function renderAdmin() {
    const tabs = [
        ["datasource", "Datasource Inventory"],
        ["health", "System Health & Dashboard"],
        ["settings", "LLM Routing & Settings"],
        ["semantic", "Semantic GitOps Editor"],
        ["links", "Observability & External Hub"],
    ];
    const tabHtml = tabs.map(([key, label]) => `
        <button class="admin-tab ${appState.admin.activeTab === key ? "active" : ""}" data-tab="${key}">${label}</button>
    `).join("");
    const content = {
        datasource: renderDatasourceTab(),
        health: renderHealthTab(),
        settings: renderSettingsTab(),
        semantic: renderSemanticTab(),
        links: renderLinksTab(),
    }[appState.admin.activeTab];
    appRoot.innerHTML = `
        <div class="shell">
            <aside class="sidebar admin-sidebar">
                <div class="sidebar-top">
                    <div class="brand">Kur Admin</div>
                    <div class="role-pill">Admin</div>
                    <div class="sidebar-kpi">Control Center</div>
                </div>
                <div class="sidebar-section">${tabHtml}</div>
                <div class="sidebar-footer">
                    <button id="goChatBtn" class="btn-secondary full-btn">Go to Chat</button>
                    <button id="logoutBtn" class="btn-primary full-btn">Logout</button>
                </div>
            </aside>
            <main class="chat-main">
                <header class="chat-header">
                    <div class="admin-header-row">
                        <div>
                            <div class="header-title">Admin Control Portal</div>
                            <div class="header-subtitle">Datasource + Health + Routing + Semantic control surface</div>
                        </div>
                        <button id="themeToggleBtn" class="btn-secondary">${appState.theme === "dark" ? "Light" : "Dark"} Mode</button>
                    </div>
                </header>
                <div class="admin-content">${content}</div>
            </main>
        </div>
    `;
    document.querySelectorAll("[data-tab]").forEach((button) => {
        button.onclick = () => {
            appState.admin.activeTab = button.dataset.tab;
            renderAdmin();
        };
    });
    $("#goChatBtn")?.addEventListener("click", () => navigate("/chat"));
    $("#themeToggleBtn")?.addEventListener("click", () => toggleTheme());
    $("#logoutBtn")?.addEventListener("click", () => {
        clearAuth();
        navigate("/login");
    });
    $("#adminSettingsForm")?.addEventListener("submit", async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const payload = Object.fromEntries(form.entries());
        if (!payload.openai_api_key || payload.openai_api_key.includes("•")) {
            delete payload.openai_api_key;
        }
        if (!payload.anthropic_api_key || payload.anthropic_api_key.includes("•")) {
            delete payload.anthropic_api_key;
        }
        if (!payload.gemini_api_key || payload.gemini_api_key.includes("•")) {
            delete payload.gemini_api_key;
        }
        if (!payload.groq_api_key || payload.groq_api_key.includes("•")) {
            delete payload.groq_api_key;
        }
        await apiJson("/api/admin/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        await loadAdminData();
        renderAdmin();
    });
    document.querySelectorAll("[data-toggle-password]").forEach((button) => {
        button.onclick = () => {
            const target = document.getElementById(button.dataset.togglePassword || "");
            if (!target) return;
            target.type = target.type === "password" ? "text" : "password";
        };
    });
    document.querySelectorAll("input[name='llm_mode']").forEach((radio) => {
        radio.onchange = () => syncLlmModeForm();
    });
    document.querySelectorAll(".provider-select").forEach((select) => {
        select.onchange = () => syncModelInputsByProvider();
    });
    document.querySelectorAll("[data-health-toggle]").forEach((button) => {
        button.onclick = () => {
            const key = button.dataset.healthToggle;
            appState.admin.healthExpanded[key] = !appState.admin.healthExpanded[key];
            renderAdmin();
        };
    });
    syncLlmModeForm();
    syncModelInputsByProvider();
    $("#refreshHealthBtn")?.addEventListener("click", async () => {
        await loadAdminData();
        renderAdmin();
    });
    $("#saveSemanticBtn")?.addEventListener("click", async () => {
        const editor = $("#semanticEditor");
        await apiJson("/api/admin/semantic/save", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ content: editor?.value || "" }),
        });
        await apiJson("/api/admin/semantic/reload", { method: "POST" });
        await loadAdminData();
        renderAdmin();
    });
    $("#reloadSemanticBtn")?.addEventListener("click", async () => {
        await apiJson("/api/admin/semantic/reload", { method: "POST" });
        await loadAdminData();
        renderAdmin();
    });
}

async function renderApp() {
    const pathname = window.location.pathname;
    if (!guardRoute(pathname)) return;
    if (pathname === "/login") {
        renderLogin();
        return;
    }
    if (pathname.startsWith("/admin")) {
        await loadAdminData();
        renderAdmin();
        return;
    }
    await loadHistory();
    if (appState.currentThreadId) {
        const payload = await apiJson(`/api/chat/history/${appState.currentThreadId}`);
        appState.messages = payload.items || [];
    }
    renderChat();
}

applyTheme(appState.theme);
renderApp();
