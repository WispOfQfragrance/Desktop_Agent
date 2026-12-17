/* MyAgent 设置窗口 — 前端逻辑
 * 所有数据通过 fetch /api/* 从 FastAPI 读写。
 */

const API = "http://127.0.0.1:8765";
let config = {};
let personas = [];
let currentPersonaId = null;
let currentPersona = null;

// ================================================================
// Boot
// ================================================================

async function fetchJSON(url, tries = 8, delay = 300) {
  let lastErr;
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch(url);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return await r.json();
    } catch (e) {
      lastErr = e;
      await new Promise(res => setTimeout(res, delay));
    }
  }
  throw lastErr;
}

async function boot() {
  try {
    const [cfg, per, cur] = await Promise.all([
      fetchJSON(`${API}/api/config`),
      fetchJSON(`${API}/api/persona`),
      fetchJSON(`${API}/api/persona/current`),
    ]);
    config = cfg;
    personas = per;
    currentPersona = cur;
    currentPersonaId = cur?.id ?? per[0]?.id;

    document.getElementById("boot").remove();
    document.getElementById("rail").hidden = false;
    document.getElementById("main").hidden = false;
    document.getElementById("status").textContent = "已连接";
    document.getElementById("status").classList.add("ok");

    await render();
  } catch (e) {
    document.getElementById("boot").textContent = `连接后端失败: ${e.message}`;
    document.getElementById("boot").style.color = "var(--err)";
    console.error(e);
  }
}

// ================================================================
// Rail 切换
// ================================================================

document.addEventListener("click", async (e) => {
  const btn = e.target.closest(".rail-btn");
  if (!btn) return;
  document.querySelectorAll(".rail-btn").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  const page = btn.dataset.page;
  const main = document.getElementById("main");
  main.innerHTML = "";
  const html = await renderPage(page);
  main.innerHTML = html;
  wirePage(page);
});

// ================================================================
// Pages
// ================================================================

async function render() {
  const first = document.querySelector(".rail-btn.active")?.dataset.page ?? "chat";
  const main = document.getElementById("main");
  const html = await renderPage(first);
  main.innerHTML = html;
  wirePage(first);
}

function renderPage(page) {
  switch (page) {
    case "chat":     return renderChat();
    case "tools":    return renderTools();
    case "common":   return renderCommon();
    case "persona":  return renderPersona();
    case "llm":      return renderLLM();
    case "about":    return renderAbout();
    default:         return "";
  }
}

function wirePage(page) {
  if (page === "chat")    wireChat();
  if (page === "tools")   wireTools();
  if (page === "common")  wireCommon();
  if (page === "persona") wirePersona();
  if (page === "llm")     wireLLM();
  if (page === "about")   wireAbout();
}

// ---------- Chat ----------

let chatHistoryCache = [];

async function renderChat() {
  let msgsHtml = '<div class="msg system">加载中…</div>';
  try {
    const resp = await fetch(`${API}/api/chat/history`).then(r => r.json());
    chatHistoryCache = resp.messages || [];
    msgsHtml = chatHistoryCache.length
      ? chatHistoryCache.map(m => `<div class="msg ${m.role}">${escapeHtml(m.content)}</div>`).join("")
      : `<div class="msg system">开始和 <b>${currentPersona?.name ?? "Agent"}</b> 对话吧 👋</div>`;
  } catch (e) {
    msgsHtml = `<div class="msg system">加载历史失败: ${e.message}</div>`;
  }

  return `
    <div id="chat-view">
      <h1>对话 · ${currentPersona?.name ?? ""}</h1>
      <p class="page-desc">打字发消息,Agent 会立即回复。</p>
      <div id="chat-messages">${msgsHtml}</div>
      <div id="chat-input-row">
        <textarea id="chat-input" rows="1" placeholder="打字,Enter 发送 / Shift+Enter 换行..."></textarea>
        <button id="chat-send">发送</button>
        <button id="chat-clear">清空</button>
      </div>
    </div>
  `;
}

function wireChat() {
  const input = document.getElementById("chat-input");
  const send  = document.getElementById("chat-send");
  const clear = document.getElementById("chat-clear");
  const box   = document.getElementById("chat-messages");
  if (!input || !send) return;

  // 自动聚焦
  setTimeout(() => input.focus(), 50);

  // Enter 发送,Shift+Enter 换行
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendClick();
    }
    // 自适应高度
    requestAnimationFrame(() => {
      input.style.height = "auto";
      input.style.height = Math.min(input.scrollHeight, 120) + "px";
    });
  });

  send.addEventListener("click", sendClick);

  clear?.addEventListener("click", async () => {
    try {
      const r = await fetch(`${API}/api/chat/history`, { method: "DELETE" });
      if (r.ok) {
        chatHistoryCache = [];
        box.innerHTML = `<div class="msg system">新对话开始 ✨</div>`;
        toast("已清空", "ok");
      }
    } catch (e) { toast("清空失败", "err"); }
  });

  async function sendClick() {
    const text = input.value.trim();
    if (!text) return;

    // 先把用户消息加到界面上
    appendMsg("user", text);
    input.value = "";
    input.style.height = "auto";
    send.disabled = true;

    // 加 typing 占位
    const typing = appendMsg("assistant", "...思考中…");

    try {
      const resp = await fetch(`${API}/api/chat`, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ text }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      // 替换 typing 为真实回复
      typing.textContent = data.reply;
      typing.classList.remove("assistant");  // 先移除
      typing.className = "msg assistant";   // 再加上,也算是刷新
    } catch (e) {
      typing.textContent = `(回复失败: ${e.message})`;
      typing.classList.add("err");
    } finally {
      send.disabled = false;
      input.focus();
    }
  }

  function appendMsg(role, text) {
    const el = document.createElement("div");
    el.className = `msg ${role}`;
    el.textContent = text;
    box.appendChild(el);
    box.scrollTop = box.scrollHeight;
    return el;
  }
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, c => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

// ---------- 常用 ----------
function renderCommon() {
  return `
    <h1>常用</h1>
    <p class="page-desc">基础行为开关。</p>

    <div class="row">
      <label>开机自启<span class="hint">Windows 登录时自动启动</span></label>
      <div class="inputs">
        <div class="row-inline">
          <input type="checkbox" id="f-autostart" ${config.autostart ? "checked" : ""}>
          <label for="f-autostart">开启</label>
        </div>
      </div>
    </div>

    <div class="row">
      <label>宠物位置<span class="hint">屏幕角落</span></label>
      <div class="inputs">
        <select id="f-window-position">
          ${["bottom-right","bottom-left","top-right","top-left","center"]
            .map(p => `<option value="${p}" ${config.window_position===p?"selected":""}>${p}</option>`).join("")}
        </select>
      </div>
    </div>

    <div class="row">
      <label>气泡风格</label>
      <div class="inputs">
        <select id="f-bubble-style">
          ${["pink","white","dark"].map(s =>
            `<option value="${s}" ${config.bubble_style===s?"selected":""}>${s}</option>`).join("")}
        </select>
      </div>
    </div>

    <div class="row">
      <label>步间隔<span class="hint">工具执行之间的间隔(ms)</span></label>
      <div class="inputs">
        <input type="number" id="f-step" min="50" max="2000" value="${config.step_interval_ms ?? 350}">
      </div>
    </div>

    <div class="row">
      <label>超时<span class="hint">菜单超时(s)</span></label>
      <div class="inputs">
        <input type="number" id="f-menu-timeout" min="2" max="60" value="${config.menu_timeout_s ?? 10}">
      </div>
    </div>

    <div class="btn-row">
      <button class="btn" id="save-common">保存</button>
    </div>
  `;
}

function wireCommon() {
  document.getElementById("save-common")?.addEventListener("click", async () => {
    const patch = {
      autostart:        document.getElementById("f-autostart").checked,
      window_position:  document.getElementById("f-window-position").value,
      bubble_style:     document.getElementById("f-bubble-style").value,
      step_interval_ms: Number(document.getElementById("f-step").value),
      menu_timeout_s:    Number(document.getElementById("f-menu-timeout").value),
    };
    await patchConfig(patch);
  });
}

// ---------- Persona ----------
function renderPersona() {
  return `
    <h1>Persona</h1>
    <p class="page-desc">选一个角色,决定 Agent 说话的风格。</p>
    <div class="persona-list">
      ${personas.map(p => `
        <div class="persona-card ${p.id===currentPersonaId?"active":""}" data-id="${p.id}">
          <div class="pname">${p.name}${p.meta?.builtin ? '<span class="badge builtin">内置</span>' : '<span class="badge">自定义</span>'}</div>
          <div class="pid">${p.id}</div>
        </div>
      `).join("")}
    </div>
  `;
}

function wirePersona() {
  document.querySelectorAll(".persona-card").forEach(card => {
    card.addEventListener("click", async () => {
      const id = card.dataset.id;
      const ok = await fetch(`${API}/api/persona/current`, {
        method: "PUT", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ id }),
      });
      if (ok.ok) {
        currentPersonaId = id;
        const sel = personas.find(p => p.id === id);
        currentPersona = sel || currentPersona;
        document.querySelectorAll(".persona-card").forEach(c => c.classList.remove("active"));
        card.classList.add("active");
        toast("已切换", "ok");
      } else {
        toast("切换失败", "err");
      }
    });
  });
}

// ---------- LLM ----------
function renderLLM() {
  return `
    <h1>LLM Provider</h1>
    <p class="page-desc">选一个大模型提供商,配置它的密钥和模型。</p>

    <div class="row">
      <label>Provider</label>
      <div class="inputs">
        <select id="f-provider">
          ${["deepseek","openai","moonshot","qwen","zhipu","ollama"].map(p =>
            `<option value="${p}" ${config.llm_provider===p?"selected":""}>${p}</option>`).join("")}
        </select>
      </div>
    </div>

    <div class="row">
      <label>API Key<span class="hint">Ollama 不需要</span></label>
      <div class="inputs">
        <input type="password" id="f-key" placeholder="sk-..." value="${config.llm_api_key==='none'?'':(config.llm_api_key||"")}">
      </div>
    </div>

    <div class="row">
      <label>Base URL</label>
      <div class="inputs">
        <input type="text" id="f-base" value="${config.llm_base_url||""}">
      </div>
    </div>

    <div class="row">
      <label>模型名</label>
      <div class="inputs">
        <input type="text" id="f-model" value="${config.llm_model||""}">
      </div>
    </div>

    <div class="row">
      <label>启用 LLM<span class="hint">关掉就只用硬编码宏指令</span></label>
      <div class="inputs">
        <div class="row-inline">
          <input type="checkbox" id="f-enabled" ${config.llm_enabled!==false?"checked":""}>
          <label for="f-enabled">开启</label>
        </div>
      </div>
    </div>

    <div class="btn-row">
      <button class="btn" id="save-llm">保存</button>
      <button class="btn ghost" id="test-llm">测试连接</button>
    </div>
    <div id="test-result" style="margin-top:10px;color:var(--fg-dim);font-size:12px"></div>
  `;
}

function wireLLM() {
  document.getElementById("save-llm")?.addEventListener("click", async () => {
    const patch = {
      llm_provider:  document.getElementById("f-provider").value,
      llm_api_key:   document.getElementById("f-key").value || "none",
      llm_base_url:  document.getElementById("f-base").value,
      llm_model:     document.getElementById("f-model").value,
      llm_enabled:   document.getElementById("f-enabled").checked,
    };
    await patchConfig(patch);
  });

  document.getElementById("test-llm")?.addEventListener("click", async () => {
    const patch = {
      llm_provider:  document.getElementById("f-provider").value,
      llm_api_key:   document.getElementById("f-key").value || "none",
      llm_base_url:  document.getElementById("f-base").value,
      llm_model:     document.getElementById("f-model").value,
    };
    document.getElementById("test-result").textContent = "测试中...";
    try {
      await patchConfig(patch, false);
      const st = await fetch(`${API}/api/status`).then(r => r.json());
      document.getElementById("test-result").textContent =
        `后端 OK (state=${st.orchestrator_state}, ws=${st.ws_connected?1:0})`;
      document.getElementById("test-result").style.color = "var(--ok)";
    } catch (e) {
      document.getElementById("test-result").textContent = `失败: ${e.message}`;
      document.getElementById("test-result").style.color = "var(--err)";
    }
  });
}

// ---------- Tools ----------

function renderTools() {
  return `
    <h1>工具控制台</h1>
    <p class="page-desc">直接操作工具,不经过 AI。调不通的话看下面 result 框报错。</p>

    <div class="tool-grid">
      <!-- 截图 -->
      <div class="tool-card">
        <div class="tool-title">📷 截图</div>
        <div class="tool-row">
          <input id="sc-path" placeholder="保存路径(空=桌面时间戳)" style="flex:1">
          <button id="btn-sc">截图</button>
        </div>
      </div>

      <!-- 列目录 -->
      <div class="tool-card">
        <div class="tool-title">📁 列目录</div>
        <div class="tool-row">
          <input id="ls-path" placeholder="路径,例 D:\\ " style="flex:1">
          <button id="btn-ls">列出</button>
        </div>
      </div>

      <!-- 读文件 -->
      <div class="tool-card">
        <div class="tool-title">📖 读文件</div>
        <div class="tool-row">
          <input id="rf-path" placeholder="文件完整路径" style="flex:1">
          <button id="btn-rf">读取</button>
        </div>
      </div>

      <!-- 写文件 -->
      <div class="tool-card">
        <div class="tool-title">✍ 写文件(覆盖)</div>
        <div class="tool-row">
          <input id="wf-path" placeholder="文件路径" style="flex:1">
        </div>
        <div class="tool-row">
          <textarea id="wf-content" placeholder="文件内容" rows="3" style="flex:1"></textarea>
        </div>
        <div class="tool-row">
          <button id="btn-wf">写入</button>
        </div>
      </div>

      <!-- 删文件 -->
      <div class="tool-card">
        <div class="tool-title">🗑 删文件/目录</div>
        <div class="tool-row">
          <input id="dl-path" placeholder="完整路径(危险!)" style="flex:1">
          <button id="btn-dl" style="background:#a04040">删除</button>
        </div>
      </div>

      <!-- 跑命令 -->
      <div class="tool-card">
        <div class="tool-title">💻 跑命令</div>
        <div class="tool-row">
          <input id="cmd-input" placeholder="shell 命令,例 dir D:\\ " style="flex:1">
          <button id="btn-cmd">执行</button>
        </div>
      </div>
    </div>

    <!-- Result 框 -->
    <div style="margin-top:20px">
      <div style="color:var(--fg-dim);font-size:12px;margin-bottom:6px">执行结果:</div>
      <pre id="tool-result" style="background:#0f1118;border:1px solid var(--border);border-radius:6px;padding:12px;color:#9ae;background:#0f1118;max-height:300px;overflow:auto;font-size:12px;line-height:1.6">等待操作…</pre>
    </div>
  `;
}

function wireTools() {
  const $ = id => document.getElementById(id);
  const resultEl = $("tool-result");
  const show = (text) => {
    if (typeof text === "string") resultEl.textContent = text;
    else resultEl.textContent = JSON.stringify(text, null, 2);
  };

  const callTool = async (tool, args) => {
    resultEl.textContent = `⏳ 正在执行 ${tool}…`;
    resultEl.style.color = "#cdd";
    try {
      const r = await fetch(`${API}/api/tool`, {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({tool, args}),
      });
      const data = await r.json();
      show(data.result ?? data);
      if (data.ok && (data.result?.ok !== false)) {
        resultEl.style.color = "#9fe09f";
      } else {
        resultEl.style.color = "#ffb070";
      }
    } catch (e) {
      show(`❌ 调用失败: ${e.message}`);
      resultEl.style.color = "#ff8888";
    }
  };

  $("btn-sc").onclick = () => callTool("take_screenshot", {
    path: $("sc-path").value.trim() || undefined,
  });

  $("btn-ls").onclick = () => callTool("list_files", {
    path: $("ls-path").value.trim() || ".",
  });

  $("btn-rf").onclick = () => callTool("read_file", {
    path: $("rf-path").value.trim(),
  });

  $("btn-wf").onclick = () => {
    const path = $("wf-path").value.trim();
    const content = $("wf-content").value;
    if (!path) { show("请先填文件路径"); return; }
    callTool("write_file", { path, content });
  };

  $("btn-dl").onclick = () => {
    const path = $("dl-path").value.trim();
    if (!path) return;
    if (!confirm(`确认删除 ${path} ?`)) return;
    callTool("delete_file", { path });
  };

  $("btn-cmd").onclick = () => callTool("run_command", {
    command: $("cmd-input").value.trim(),
  });
}

// ---------- About ----------
function renderAbout() {
  return `
    <h1>关于</h1>
    <p class="page-desc">MyAgent — 仿照 Coopanion 结构的 Python 版桌面 Agent。</p>
    <div style="padding:16px 0;border-bottom:1px solid var(--border);color:var(--fg-dim);font-size:12px;line-height:1.8">
      <div>后端 FastAPI + asyncio</div>
      <div>前端 PyQt5 QWebEngineView</div>
      <div>Persona / Seed / Memory / LLM Provider 四层架构</div>
      <div style="margin-top:8px">后端端口:<span style="color:var(--fg)">${config.ws_port || 8765}</span></div>
      <div>API:<span style="color:var(--fg)">${API}</span></div>
    </div>
  `;
}
function wireAbout() {}

// ================================================================
// Helpers
// ================================================================

async function patchConfig(patch, showToast = true) {
  try {
    const resp = await fetch(`${API}/api/config`, {
      method: "PUT", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ data: patch }),
    });
    if (resp.ok) {
      Object.assign(config, patch);
      if (showToast) toast("已保存", "ok");
    } else {
      toast(`保存失败: ${resp.status}`, "err");
    }
  } catch (e) {
    toast(`保存失败: ${e.message}`, "err");
  }
}

let toastTimer;
function toast(text, kind = "") {
  let t = document.getElementById("toast");
  if (!t) {
    t = document.createElement("div");
    t.id = "toast";
    document.body.appendChild(t);
  }
  t.textContent = text;
  t.className = kind;
  requestAnimationFrame(() => t.classList.add("show"));
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 1500);
}

boot();
