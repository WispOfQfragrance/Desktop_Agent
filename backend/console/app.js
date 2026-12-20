/* MyAgent 设置窗口 — 前端逻辑
 * 所有数据通过 fetch /api/* 从 FastAPI 读写。
 */

const API = "http://127.0.0.1:8765";
let config = {};
let personas = [];
let currentPersonaId = null;
let currentPersona = null;
let live2dModelsData = { current: "", models: [] };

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
    applyAppearance(config);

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

async function renderPage(page) {
  switch (page) {
    case "chat":     return renderChat();
    case "habits":   return await renderHabits();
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
  if (page === "habits")  wireHabits();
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

// ---------- 习惯 ----------
async function renderHabits() {
  try {
    live2dModelsData = await fetchJSON(`${API}/api/live2d/models`, 2);
  } catch (e) { /* 使用上一次缓存 */ }
  const skinModels = live2dModelsData.models || [];
  const curSkin = live2dModelsData.current || "";
  const style = config.bubble_style || "pink";
  const styleOpt = (val, label) => `
    <div class="style-opt ${style === val ? "active" : ""}" data-style="${val}">
      <span class="swatch ${val}"></span>${label}
    </div>`;
  const positions = [
    ["bottom-right", "右下角"], ["bottom-left", "左下角"],
    ["top-right", "右上角"], ["top-left", "左上角"], ["center", "屏幕中间"],
  ];
  const scale = Number(config.ui_scale ?? 1.28);
  const iconPx = Number(config.ui_icon_px ?? 22);
  const font = config.ui_font || "Noto Sans SC";
  const fonts = [
    ["Noto Sans SC", "Noto Sans SC(思源黑体,推荐)"],
    ["Microsoft YaHei UI", "微软雅黑"],
    ["DengXian", "等线"],
    ["SimHei", "黑体"],
    ["SimSun", "宋体"],
  ];
  return `
    <h1>习惯</h1>
    <p class="page-desc">设置桌面宠物的互动习惯与外观偏好,保存后写入配置文件;界面外观与串口控制会立即生效,其余习惯重启应用生效。</p>

    <div class="habit-grid">
      <div class="habit-card wide">
        <div class="habit-head">
          <div class="habit-title"><span class="emoji">🎨</span>界面外观</div>
        </div>
        <div class="habit-desc">调整控制台字体、整体缩放和图标大小,拖动滑块即可实时预览。</div>
        <div class="appearance-grid">
          <div class="appearance-item">
            <div class="field-label">字体</div>
            <div class="inputs">
              <select id="h-font">
                ${fonts.map(([v, l]) => `<option value="${v}" ${font === v ? "selected" : ""}>${l}</option>`).join("")}
              </select>
            </div>
          </div>
          <div class="appearance-item">
            <div class="field-label">整体缩放</div>
            <div class="range-row">
              <input type="range" id="h-scale" min="0.85" max="1.7" step="0.01" value="${scale}">
              <div class="range-val" id="h-scale-val">${scale.toFixed(2)}×</div>
            </div>
          </div>
          <div class="appearance-item">
            <div class="field-label">图标大小</div>
            <div class="range-row">
              <input type="range" id="h-icon" min="14" max="36" step="1" value="${iconPx}">
              <div class="range-val" id="h-icon-val">${iconPx} px</div>
            </div>
          </div>
        </div>
      </div>

      <div class="habit-card wide">
        <div class="habit-head">
          <div class="habit-title"><span class="emoji">👗</span>Live2D 皮肤装扮</div>
        </div>
        <div class="habit-desc">选择桌宠的 Live2D 形象,点击卡片立即切换并生效,无需重启。</div>
        <div class="skin-grid" id="h-skin-grid">
          ${skinModels.length ? skinModels.map(m => `
            <div class="skin-opt ${m.folder === curSkin ? "active" : ""}"
                 data-folder="${escapeHtml(m.folder)}" data-name="${escapeHtml(m.name)}">
              <div class="skin-avatar">${escapeHtml((m.name || "?").slice(0, 1))}</div>
              <div class="skin-info">
                <div class="skin-name">${escapeHtml(m.name)}</div>
                <div class="skin-folder">${escapeHtml(m.folder)}</div>
              </div>
              <div class="skin-state">${m.folder === curSkin ? "使用中" : "点击切换"}</div>
            </div>
          `).join("") : '<div class="hint">暂未发现 Live2D 模型</div>'}
        </div>
      </div>

      <div class="habit-card wide">
        <div class="habit-head">
          <div class="habit-title"><span class="emoji">🔌</span>串口控制</div>
          <label class="switch" title="打开/关闭串口控制">
            <input type="checkbox" id="h-serial-enabled" ${config.serial_enabled ? "checked" : ""}>
            <span class="slider"></span>
          </label>
        </div>
        <div class="habit-desc">打开后通过串口输入命令控制角色:换装、唤起/停止语音输入、关闭 AI。保存后自动连接串口,无需重启。</div>
        <div class="appearance-grid">
          <div class="appearance-item">
            <div class="field-label">串口</div>
            <div class="inputs">
              <input type="text" id="h-serial-port" placeholder="例如 COM3"
                     value="${escapeHtml(config.serial_port || "")}">
            </div>
          </div>
          <div class="appearance-item">
            <div class="field-label">波特率</div>
            <div class="inputs">
              <select id="h-serial-baud">
                ${[9600, 19200, 38400, 57600, 115200].map(b =>
                  `<option value="${b}" ${Number(config.serial_baud ?? 115200) === b ? "selected" : ""}>${b}</option>`
                ).join("")}
              </select>
            </div>
          </div>
          <div class="appearance-item">
            <div class="field-label">当前状态</div>
            <div class="serial-status" id="h-serial-status">${config.serial_enabled ? "连接中..." : "未开启"}</div>
          </div>
        </div>
        <div class="serial-cmds">
          <div><code>SKIN 胡桃</code> / <code>SKIN 大肥鱼</code> / <code>SKIN NEXT</code> — 换装</div>
          <div><code>VOICE</code> — 唤起 / 停止语音输入（再发一次停止）</div>
          <div><code>CLOSE</code> — 关闭 AI</div>
          <div><code>PING</code> / <code>HELP</code> — 测试连接 / 查看命令列表</div>
          <div class="hint">命令按行发送（以回车换行结尾），串口会返回 <code>OK ...</code> 或 <code>ERR ...</code>；也支持中文命令 <code>换装 胡桃</code>、<code>语音</code>、<code>关闭</code>。</div>
        </div>
      </div>

      <div class="habit-card">
        <div class="habit-head">
          <div class="habit-title"><span class="emoji">😴</span>闲置睡觉</div>
        </div>
        <div class="habit-desc">一段时间没有操作后,角色会进入休息姿态。</div>
        <div class="range-row">
          <input type="range" id="h-sleep" min="2" max="60" step="1"
                 value="${Number(config.idle_sleep_s ?? 6)}">
          <div class="range-val" id="h-sleep-val">${Number(config.idle_sleep_s ?? 6)} 秒</div>
        </div>
      </div>

      <div class="habit-card">
        <div class="habit-head">
          <div class="habit-title"><span class="emoji">🖱️</span>按钮唤醒距离</div>
        </div>
        <div class="habit-desc">鼠标离角色多近时浮现工具栏,数值越大越容易触发。</div>
        <div class="range-row">
          <input type="range" id="h-hover" min="30" max="220" step="5"
                 value="${Number(config.hover_pixels ?? 80)}">
          <div class="range-val" id="h-hover-val">${Number(config.hover_pixels ?? 80)} px</div>
        </div>
      </div>

      <div class="habit-card" style="grid-column: 1 / -1">
        <div class="habit-head">
          <div class="habit-title"><span class="emoji">💬</span>说话气泡风格</div>
        </div>
        <div class="habit-desc">调整角色说话时气泡的配色。</div>
        <div class="style-choice" id="h-style-choice">
          ${styleOpt("pink", "樱花粉")}
          ${styleOpt("white", "奶霜白")}
          ${styleOpt("dark", "夜空黑")}
        </div>
      </div>

      <div class="habit-card">
        <div class="habit-head">
          <div class="habit-title"><span class="emoji">⏱️</span>气泡显示时长</div>
        </div>
        <div class="habit-desc">设为 0 时气泡会一直停留,直到下一次对话或拖拽。</div>
        <div class="range-row">
          <input type="range" id="h-bubble" min="0" max="30" step="1"
                 value="${Number(config.bubble_duration ?? 8)}">
          <div class="range-val" id="h-bubble-val">${Number(config.bubble_duration ?? 8)} 秒</div>
        </div>
      </div>

      <div class="habit-card">
        <div class="habit-head">
          <div class="habit-title"><span class="emoji">📍</span>默认位置</div>
        </div>
        <div class="habit-desc">应用启动时角色出现的屏幕位置。</div>
        <div class="inputs">
          <select id="h-position">
            ${positions.map(([v, l]) =>
              `<option value="${v}" ${ (config.window_position || "bottom-right") === v ? "selected" : ""}>${l}</option>`
            ).join("")}
          </select>
        </div>
      </div>
    </div>

    <div class="btn-row">
      <button class="btn" id="save-habits">保存习惯</button>
      <span class="tip">界面外观、串口控制保存后立即生效;其余习惯重启应用生效</span>
    </div>
  `;
}

async function refreshSerialStatus() {
  const el = document.getElementById("h-serial-status");
  if (!el) return;
  try {
    const s = await fetchJSON(`${API}/api/serial/status`, 1, 200);
    if (!s.enabled) {
      el.className = "serial-status";
      el.textContent = "未开启";
    } else if (s.connected) {
      el.className = "serial-status online";
      el.textContent = `已连接 ${s.port} @ ${s.baud}`;
    } else if (!s.port) {
      el.className = "serial-status error";
      el.textContent = "未连接:请填写串口(如 COM3)";
    } else {
      el.className = "serial-status error";
      el.textContent = `未连接 ${s.port}${s.last_error ? ": " + s.last_error : ""}`;
      el.title = s.last_error || "";
    }
  } catch (e) {
    el.className = "serial-status";
    el.textContent = "状态获取失败";
  }
}

function wireHabits() {
  refreshSerialStatus();
  const rootStyle = document.documentElement.style;
  const bindRange = (id, valId, fmt, onInput) => {
    const el = document.getElementById(id);
    const out = document.getElementById(valId);
    if (!el || !out) return;
    el.addEventListener("input", () => {
      out.textContent = fmt(el.value);
      if (onInput) onInput(el.value);
    });
  };
  bindRange("h-scale", "h-scale-val", v => `${Number(v).toFixed(2)}×`,
    v => rootStyle.setProperty("--ui-scale", String(Number(v))));
  bindRange("h-icon", "h-icon-val", v => `${v} px`,
    v => rootStyle.setProperty("--ui-icon", `${Number(v)}px`));
  bindRange("h-sleep", "h-sleep-val", v => `${v} 秒`);
  bindRange("h-hover", "h-hover-val", v => `${v} px`);
  bindRange("h-bubble", "h-bubble-val", v => Number(v) === 0 ? "常驻" : `${v} 秒`);

  document.getElementById("h-font")?.addEventListener("change", (e) => {
    rootStyle.setProperty("--ui-font", `"${e.target.value}"`);
  });

  document.querySelectorAll("#h-style-choice .style-opt").forEach(opt => {
    opt.addEventListener("click", () => {
      document.querySelectorAll("#h-style-choice .style-opt").forEach(o => o.classList.remove("active"));
      opt.classList.add("active");
    });
  });

  // Live2D 皮肤:点击立即切换
  document.querySelectorAll("#h-skin-grid .skin-opt").forEach(opt => {
    opt.addEventListener("click", async () => {
      const folder = opt.dataset.folder;
      if (opt.classList.contains("active")) return;
      try {
        const r = await fetch(`${API}/api/live2d/switch`, {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({ folder }),
        });
        const data = await r.json().catch(() => ({}));
        if (!r.ok) {
          toast(`切换失败: ${data.detail || r.status}`, "err");
          return;
        }
        live2dModelsData.current = data.folder || folder;
        document.querySelectorAll("#h-skin-grid .skin-opt").forEach(o => {
          const isActive = o.dataset.folder === live2dModelsData.current;
          o.classList.toggle("active", isActive);
          const st = o.querySelector(".skin-state");
          if (st) st.textContent = isActive ? "使用中" : "点击切换";
        });
        toast(`已切换皮肤: ${data.name || opt.dataset.name}`, "ok");
      } catch (e) {
        toast(`切换失败: ${e.message}`, "err");
      }
    });
  });

  document.getElementById("save-habits")?.addEventListener("click", async () => {
    const selected = document.querySelector("#h-style-choice .style-opt.active");
    const patch = {
      ui_scale:        Number(document.getElementById("h-scale").value),
      ui_icon_px:      Number(document.getElementById("h-icon").value),
      ui_font:         document.getElementById("h-font").value,
      idle_sleep_s:    Number(document.getElementById("h-sleep").value),
      hover_pixels:    Number(document.getElementById("h-hover").value),
      bubble_style:    selected?.dataset.style || "pink",
      bubble_duration: Number(document.getElementById("h-bubble").value),
      window_position: document.getElementById("h-position").value,
      serial_enabled:  document.getElementById("h-serial-enabled").checked,
      serial_port:     (document.getElementById("h-serial-port").value || "").trim(),
      serial_baud:     Number(document.getElementById("h-serial-baud").value),
    };

    await patchConfig(patch, false);
    toast("已保存:界面外观立即生效,串口控制自动连接,其他习惯重启后生效", "ok");
    setTimeout(refreshSerialStatus, 500);
    setTimeout(refreshSerialStatus, 1400);
  });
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
  const p = currentPersona || {};
  const field = (id, label, key, placeholder, multiline = false) => `
    <div class="profile-row">
      <div class="profile-key">${label}</div>
      <div class="profile-val">
        ${multiline
          ? `<textarea id="${id}" rows="2" placeholder="${placeholder}">${escapeHtml(p[key] || "")}</textarea>`
          : `<input type="text" id="${id}" placeholder="${placeholder}" value="${escapeHtml(p[key] || "")}">`}
      </div>
    </div>`;
  return `
    <h1>Persona</h1>
    <p class="page-desc">选一个角色,并在下方表格里填写当前角色的详细设定。</p>

    <div class="persona-list">
      ${personas.map(per => `
        <div class="persona-card ${per.id===currentPersonaId?"active":""}" data-id="${per.id}">
          <div class="pname">${escapeHtml(per.name)}${per.meta?.builtin ? '<span class="badge builtin">内置</span>' : '<span class="badge">自定义</span>'}</div>
          <div class="pid">${per.id}</div>
        </div>
      `).join("")}
    </div>

    <div class="section-title">角色设定表 · ${escapeHtml(p.name || "")}</div>
    <div class="profile-table">
      <div class="profile-row profile-head">
        <div class="profile-key">设定项</div>
        <div class="profile-val">内容(按你的喜好填写,保存后立即用于对话与规划)</div>
      </div>
      ${field("p-name", "角色名称", "name", "例如:胡桃")}
      ${field("p-personality", "性格特点", "personality", "例如:古灵精怪、嘴硬心软、有点小傲娇")}
      ${field("p-likes", "喜欢做的事", "likes", "例如:写诗、捉弄人、喝茶、研究机关术")}
      ${field("p-speaking", "说话风格", "speaking_style", "例如:说话简短活泼,偶尔用夸张语气,喜欢自称本堂主")}
      ${field("p-catchphrase", "口头禅", "catchphrase", "例如:诶嘿~ / 往生堂大酬宾~")}
      ${field("p-background", "背景设定", "background", "例如:来自璃月的往生堂堂主,平时住在用户电脑桌面上", true)}
    </div>
    <div class="btn-row">
      <button class="btn" id="save-persona-profile">保存角色设定</button>
      <span class="tip">保存会基于当前角色创建自定义角色并切换过去</span>
    </div>
  `;
}

async function _rerenderPersona() {
  const main = document.getElementById("main");
  main.innerHTML = await renderPersona();
  wirePersona();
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
        toast("已切换", "ok");
        await _rerenderPersona();
      } else {
        toast("切换失败", "err");
      }
    });
  });

  document.getElementById("save-persona-profile")?.addEventListener("click", async () => {
    const payload = {
      name:         document.getElementById("p-name").value.trim(),
      personality:  document.getElementById("p-personality").value.trim(),
      likes:        document.getElementById("p-likes").value.trim(),
      speaking_style: document.getElementById("p-speaking").value.trim(),
      catchphrase:  document.getElementById("p-catchphrase").value.trim(),
      background:   document.getElementById("p-background").value.trim(),
    };
    if (!Object.values(payload).some(v => v)) {
      toast("请至少填写一项角色设定", "err");
      return;
    }
    try {
      const r = await fetch(`${API}/api/persona/profile`, {
        method: "PUT", headers: {"Content-Type": "application/json"},
        body: JSON.stringify(payload),
      });
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        toast(`保存失败: ${err.detail || r.status}`, "err");
        return;
      }
      const updated = await r.json();
      currentPersona = updated;
      currentPersonaId = updated.id;
      const idx = personas.findIndex(x => x.id === updated.id);
      if (idx >= 0) personas[idx] = updated; else personas.push(updated);
      toast("角色设定已保存并生效", "ok");
      await _rerenderPersona();
    } catch (e) {
      toast(`保存失败: ${e.message}`, "err");
    }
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

function applyAppearance(cfg) {
  const s = document.documentElement.style;
  const scale = Number(cfg.ui_scale ?? 1.28);
  const icon = Number(cfg.ui_icon_px ?? 22);
  const font = cfg.ui_font || "Noto Sans SC";
  s.setProperty("--ui-scale", String(Number.isFinite(scale) ? scale : 1.28));
  s.setProperty("--ui-icon", `${Number.isFinite(icon) ? icon : 22}px`);
  s.setProperty("--ui-font", `"${font}"`);
}

async function patchConfig(patch, showToast = true) {
  try {
    const resp = await fetch(`${API}/api/config`, {
      method: "PUT", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ data: patch }),
    });
    if (resp.ok) {
      Object.assign(config, patch);
      applyAppearance(config);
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
