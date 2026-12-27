(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const messagesEl = $("messages");
  const inputEl = $("input");
  const sendBtn = $("sendBtn");
  const resetBtn = $("resetBtn");
  const statusDot = $("statusDot");
  const statusText = $("statusText");
  const modelChip = $("modelChip");

  const promptBtn = $("promptBtn");
  const promptModal = $("promptModal");
  const promptInput = $("promptInput");
  const promptSave = $("promptSave");
  const promptCancel = $("promptCancel");
  const promptClose = $("promptClose");
  const promptError = $("promptError");

  let systemPrompt = "";
  let busy = false;

  // ---------- Rendering ----------
  function escapeHtml(str) {
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatText(raw) {
    let html = escapeHtml(raw);
    html = html.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    html = html.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    return html;
  }

  function timeLabel() {
    return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function nearBottom() {
    return messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight < 120;
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function showEmptyState() {
    messagesEl.innerHTML = "";
    const box = document.createElement("div");
    box.className = "empty-state";
    box.innerHTML =
      '<div class="glyph">// // //</div>' +
      '<p>CHANNEL OPEN. BEGIN THE SCENE.</p>' +
      '<p class="small">Ask Knox about a project, describe what you are working on, or just start talking.<br>' +
      'Edit the SYSTEM PROMPT to change Knox\'s base instructions.</p>';
    messagesEl.appendChild(box);
  }

  function addMessage(role, content, opts = {}) {
    if (messagesEl.querySelector(".empty-state")) messagesEl.innerHTML = "";

    const wrap = document.createElement("div");
    wrap.className = `msg ${role}${opts.error ? " error" : ""}`;

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    meta.innerHTML =
      `<span class="tag">${role === "user" ? "YOU" : "KNOX"}</span>` +
      `<span class="time">${opts.time || timeLabel()}</span>`;

    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";
    bubble.innerHTML = formatText(content);

    wrap.appendChild(meta);
    wrap.appendChild(bubble);
    messagesEl.appendChild(wrap);
    scrollToBottom();

    return {
      wrap,
      bubble,
      setContent(text, streaming = false) {
        bubble.innerHTML = formatText(text);
        bubble.classList.toggle("cursor-blink", streaming);
        if (nearBottom()) scrollToBottom();
      },
    };
  }

  // ---------- Status ----------
  function setBusy(value) {
    busy = value;
    sendBtn.disabled = value;
    resetBtn.disabled = value;
    promptBtn.disabled = value;
    statusDot.className = "dot" + (value ? " busy" : "");
    statusText.textContent = value ? "RECEIVING..." : "ONLINE";
  }

  function setOffline() {
    statusDot.className = "dot offline";
    statusText.textContent = "OFFLINE";
  }

  // ---------- API ----------
  async function loadState() {
    try {
      const res = await fetch("/api/state", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      systemPrompt = data.system_prompt || "";
      modelChip.textContent = `MODEL: ${(data.model || "unknown").toUpperCase()}`;

      messagesEl.innerHTML = "";
      if (data.history && data.history.length) {
        for (const msg of data.history) addMessage(msg.role, msg.content);
      } else {
        showEmptyState();
      }
    } catch (err) {
      setOffline();
      showEmptyState();
      addMessage("assistant", `Could not connect to the KNOX server: ${err.message}`, {
        error: true,
      });
    }
  }

  async function sendMessage() {
    const text = inputEl.value.trim();
    if (!text || busy) return;

    inputEl.value = "";
    autoResize();
    addMessage("user", text);

    const reply = addMessage("assistant", "", { time: "--:--" });
    reply.bubble.classList.add("cursor-blink");
    messagesEl.lastElementChild.querySelector(".time").textContent = timeLabel();

    setBusy(true);
    let full = "";
    let failed = false;

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text }),
      });

      if (!res.ok || !res.body) {
        let detail = `HTTP ${res.status}`;
        try {
          const err = await res.json();
          if (err.error) detail = err.error;
        } catch (_) {}
        throw new Error(detail);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let newline;
        while ((newline = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, newline).trim();
          buffer = buffer.slice(newline + 1);
          if (!line) continue;

          let event;
          try {
            event = JSON.parse(line);
          } catch (_) {
            continue;
          }

          if (event.error) {
            failed = true;
            reply.wrap.classList.add("error");
            reply.setContent(event.error);
          } else if (event.delta) {
            full += event.delta;
            reply.setContent(full, true);
          }
        }
      }

      if (!full && !failed) {
        failed = true;
        reply.wrap.classList.add("error");
        reply.setContent("[empty response from model]");
      } else if (!failed) {
        reply.setContent(full, false);
      }
    } catch (err) {
      failed = true;
      reply.wrap.classList.add("error");
      reply.setContent(`Connection error: ${err.message}`);
    } finally {
      reply.bubble.classList.remove("cursor-blink");
      setBusy(false);
      inputEl.focus();
    }
  }

  async function resetSession() {
    if (busy) return;
    setBusy(true);
    try {
      await fetch("/api/reset", { method: "POST" });
      showEmptyState();
      setBusy(false);
      inputEl.focus();
    } catch (err) {
      setBusy(false);
      addMessage("assistant", `Could not reset session: ${err.message}`, { error: true });
    }
  }

  // ---------- Prompt modal ----------
  function openPromptModal() {
    promptInput.value = systemPrompt;
    promptError.classList.add("hidden");
    promptModal.classList.remove("hidden");
    promptInput.focus();
  }

  function closePromptModal() {
    promptModal.classList.add("hidden");
  }

  async function savePrompt() {
    const value = promptInput.value.trim();
    if (!value) {
      promptError.textContent = "Prompt cannot be empty.";
      promptError.classList.remove("hidden");
      return;
    }
    promptSave.disabled = true;
    try {
      const res = await fetch("/api/prompt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ system_prompt: value }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      systemPrompt = value;
      showEmptyState();
      closePromptModal();
    } catch (err) {
      promptError.textContent = `Could not save prompt: ${err.message}`;
      promptError.classList.remove("hidden");
    } finally {
      promptSave.disabled = false;
    }
  }

  // ---------- Input ----------
  function autoResize() {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 150) + "px";
  }

  inputEl.addEventListener("input", autoResize);
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  sendBtn.addEventListener("click", sendMessage);
  resetBtn.addEventListener("click", resetSession);

  promptBtn.addEventListener("click", openPromptModal);
  promptCancel.addEventListener("click", closePromptModal);
  promptClose.addEventListener("click", closePromptModal);
  promptSave.addEventListener("click", savePrompt);
  promptModal.addEventListener("click", (e) => {
    if (e.target === promptModal) closePromptModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !promptModal.classList.contains("hidden")) closePromptModal();
  });

  // ---------- Boot ----------
  loadState();
  inputEl.focus();
})();
