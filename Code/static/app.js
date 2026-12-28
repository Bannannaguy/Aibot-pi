// The outer `(() => { ... })();` is an immediately-invoked function expression:
// it keeps these variables private so they do not leak into the global scope.
(() => {
  "use strict";

  // Short helper: $("input") is the same as document.getElementById("input").
  const $ = (id) => document.getElementById(id);
  const messagesEl = $("messages");
  const inputEl = $("input");
  const sendBtn = $("sendBtn");
  const resetBtn = $("resetBtn");
  const statusDot = $("statusDot");
  const statusText = $("statusText");
  const modelChip = $("modelChip");
  const moodChip = $("moodChip");

  const voiceBtn = $("voiceBtn");
  const micBtn = $("micBtn");
  const promptBtn = $("promptBtn");
  const promptModal = $("promptModal");
  const promptInput = $("promptInput");
  const promptSave = $("promptSave");
  const promptCancel = $("promptCancel");
  const promptClose = $("promptClose");
  const promptError = $("promptError");

  const memoryBtn = $("memoryBtn");
  const memoryModal = $("memoryModal");
  const memoryInput = $("memoryInput");
  const memoryCategory = $("memoryCategory");
  const memoryAdd = $("memoryAdd");
  const memoryFilters = $("memoryFilters");
  const memoryList = $("memoryList");
  const memoryClose = $("memoryClose");
  const memoryDone = $("memoryDone");
  const memoryError = $("memoryError");

  const MEMORY_CATEGORIES = [
    { key: "short_term", label: "SHORT-TERM" },
    { key: "personal", label: "PERSONAL" },
    { key: "preferences", label: "PREFERENCES" },
    { key: "routine", label: "ROUTINE" },
    { key: "general", label: "GENERAL" },
  ];
  const CATEGORY_LABELS = Object.fromEntries(
    MEMORY_CATEGORIES.map((c) => [c.key, c.label])
  );

  let systemPrompt = "";
  let busy = false;
  let recording = false;
  let micPressed = false;
  let voiceEnabled = localStorage.getItem("knox.voice") !== "0";
  let memoryItems = [];
  let memoryFilter = "all";
  let moodPollTimer = null;
  let moodPollCount = 0;

  // ---------- Rendering ----------
  // Convert <, >, &, quotes into safe HTML codes so user/model text cannot
  // inject HTML tags or scripts into the page (XSS protection).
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

  // Check whether the user is already near the bottom of the chat. If they
  // scrolled up to read old messages, we should not yank them back down.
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
    micBtn.disabled = value;
    resetBtn.disabled = value;
    promptBtn.disabled = value;
    statusDot.className = "dot" + (value ? " busy" : "");
    statusText.textContent = value ? "RECEIVING..." : "ONLINE";
  }

  function mic_pressed() {
    // Returns true once after the MIC button was pressed, then resets.
    if (!micPressed) return false;
    micPressed = false;
    return true;
  }

  function updateVoiceButton() {
    voiceBtn.textContent = `VOICE: ${voiceEnabled ? "ON" : "OFF"}`;
    voiceBtn.classList.toggle("active", voiceEnabled);
    voiceBtn.title = voiceEnabled
      ? "Knox's replies are spoken out loud"
      : "Click to speak Knox's replies out loud";
  }

  function speakReply(text) {
    // Fire-and-forget: speak in the background so the chat stays responsive.
    fetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    }).catch(() => {});
  }

  async function listenMessage() {
    if (busy || recording) return;
    recording = true;
    micBtn.disabled = true;
    micBtn.textContent = "LISTENING";
    micBtn.classList.add("listening");
    statusDot.className = "dot busy";
    statusText.textContent = "LISTENING...";

    let heard = "";
    try {
      const res = await fetch("/api/voice/listen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ seconds: 5 }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      heard = (data.text || "").trim();
      if (!heard) throw new Error("No speech recognized. Try again.");
    } catch (err) {
      addMessage("assistant", `Voice input failed: ${err.message}`, { error: true });
    } finally {
      recording = false;
      micBtn.disabled = false;
      micBtn.textContent = "MIC";
      micBtn.classList.remove("listening");
      if (!busy) {
        statusDot.className = "dot";
        statusText.textContent = "ONLINE";
      }
    }

    if (heard) {
      inputEl.value = heard;
      autoResize();
      await sendMessage();
    }
  }

  function setOffline() {
    statusDot.className = "dot offline";
    statusText.textContent = "OFFLINE";
  }

  // ---------- Mood ----------
  function fallbackMoodLabel(value) {
    if (value <= -4) return "furious";
    if (value <= -2) return "angry";
    if (value === -1) return "annoyed";
    if (value === 0) return "neutral";
    if (value <= 2) return "pleased";
    if (value <= 4) return "happy";
    return "delighted";
  }

  function updateMood(value, label) {
    let mood = Number(value);
    if (!Number.isFinite(mood)) mood = 0;
    mood = Math.max(-5, Math.min(5, Math.round(mood)));
    const sign = mood > 0 ? "+" : "";
    const textLabel = (label || fallbackMoodLabel(mood)).toUpperCase();
    moodChip.textContent = `MOOD: ${sign}${mood} ${textLabel}`;
    moodChip.classList.remove("mood-pos", "mood-neg", "mood-zero");
    moodChip.classList.add(mood > 0 ? "mood-pos" : mood < 0 ? "mood-neg" : "mood-zero");
    moodChip.title = `Knox's mood: ${sign}${mood} (-5 mad to +5 happy)`;
  }

  // `async` means this function returns a Promise. `await` pauses this function
  // until the network request finishes, without freezing the rest of the page.
  async function refreshMood() {
    try {
      const res = await fetch("/api/mood", { cache: "no-store" });
      // res.ok is false for errors like 404 or 500.
      if (!res.ok) return null;
      const data = await res.json();
      updateMood(data.mood, data.label);
      return data;
    } catch (_) {
      // Network failure (server stopped, etc.); the UI simply keeps its old mood.
      return null;
    }
  }

  function stopMoodPolling() {
    if (moodPollTimer !== null) {
      clearTimeout(moodPollTimer);
      moodPollTimer = null;
    }
  }

  // Memory classification runs in a background thread on the server, so the
  // page checks back every ~1.2 seconds while `pending` is above zero.
  // The count limit prevents polling forever if something gets stuck.
  async function pollMoodUntilDone() {
    moodPollTimer = null;
    const data = await refreshMood();
    // If the memories window is open, refresh its list too.
    if (!memoryModal.classList.contains("hidden")) loadMemories();
    // Older servers did not send `pending`; keep a short fallback poll.
    const serverOld = data && typeof data.pending !== "number";
    if (data && data.pending > 0 && moodPollCount < 80) {
      moodPollCount++;
      moodPollTimer = setTimeout(pollMoodUntilDone, 1200);
    } else if (serverOld && moodPollCount < 6) {
      moodPollCount++;
      moodPollTimer = setTimeout(pollMoodUntilDone, 1500);
    } else {
      moodPollCount = 0;
    }
  }

  function scheduleMoodRefresh() {
    stopMoodPolling();
    moodPollCount = 0;
    // Wait 600 ms before the first poll so the server can start its background job.
    moodPollTimer = setTimeout(pollMoodUntilDone, 600);
  }

  // ---------- API ----------
  async function loadState() {
    try {
      const res = await fetch("/api/state", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      systemPrompt = data.system_prompt || "";
      modelChip.textContent = `MODEL: ${(data.model || "unknown").toUpperCase()}`;
      updateMood(data.mood, data.mood_label);
      if (data.pending_updates > 0) scheduleMoodRefresh();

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

      // Streaming response: read the body in small pieces instead of waiting
      // for the whole reply. Each network chunk may contain zero, one, or many
      // complete NDJSON lines, so `buffer` holds unfinished text between reads.
      const reader = res.body.getReader();
      const decoder = new TextDecoder(); // turns raw bytes into text
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        // stream: true handles multi-byte characters split across chunks.
        buffer += decoder.decode(value, { stream: true });

        // Pull out every complete line (each line is one JSON object).
        let newline;
        while ((newline = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, newline).trim();
          buffer = buffer.slice(newline + 1); // keep the unfinished remainder
          if (!line) continue;

          let event;
          try {
            event = JSON.parse(line);
          } catch (_) {
            // Ignore a malformed line instead of breaking the whole chat.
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
      // `finally` always runs, whether the request succeeded or failed, so the
      // input box never stays locked.
      reply.bubble.classList.remove("cursor-blink");
      setBusy(false);
      if (!failed) {
        if (voiceEnabled && full.trim()) speakReply(full);
        refreshMood();
        scheduleMoodRefresh();
      }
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

  // ---------- Memories modal ----------
  function categoryLabel(category) {
    return CATEGORY_LABELS[category] || CATEGORY_LABELS.general;
  }

  function renderMemoryFilters(memories) {
    memoryFilters.innerHTML = "";
    const filters = [{ key: "all", label: "ALL" }, ...MEMORY_CATEGORIES];
    for (const filter of filters) {
      const count =
        filter.key === "all"
          ? memories.length
          : memories.filter((m) => (m.category || "general") === filter.key).length;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "memory-filter" + (memoryFilter === filter.key ? " active" : "");
      btn.textContent = `${filter.label} (${count})`;
      btn.addEventListener("click", () => {
        memoryFilter = filter.key;
        renderMemories(memoryItems);
      });
      memoryFilters.appendChild(btn);
    }
  }

  function renderMemories(memories) {
    memoryItems = memories || [];
    renderMemoryFilters(memoryItems);
    memoryList.innerHTML = "";
    const visible =
      memoryFilter === "all"
        ? memoryItems
        : memoryItems.filter((m) => (m.category || "general") === memoryFilter);
    if (!visible.length) {
      const empty = document.createElement("p");
      empty.className = "memory-empty";
      empty.textContent = memoryItems.length
        ? "No memories in this category."
        : "No memories saved yet.";
      memoryList.appendChild(empty);
      return;
    }
    for (const mem of visible) {
      const item = document.createElement("div");
      item.className = "memory-item";

      const content = document.createElement("div");
      content.className = "memory-content";

      const category = mem.category || "general";
      const tag = document.createElement("span");
      tag.className = `memory-cat cat-${category}`;
      tag.textContent = categoryLabel(category);

      const text = document.createElement("span");
      text.className = "memory-text";
      text.textContent = mem.text;

      content.appendChild(tag);
      content.appendChild(text);

      const del = document.createElement("button");
      del.className = "icon-btn";
      del.type = "button";
      del.title = "Delete memory";
      del.setAttribute("aria-label", "Delete memory");
      del.innerHTML = "&times;";
      del.addEventListener("click", () => deleteMemory(mem.text));

      item.appendChild(content);
      item.appendChild(del);
      memoryList.appendChild(item);
    }
  }

  async function loadMemories() {
    try {
      const res = await fetch("/api/memories", { cache: "no-store" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      memoryError.classList.add("hidden");
      renderMemories(data.memories);
    } catch (err) {
      memoryError.textContent = `Could not load memories: ${err.message}`;
      memoryError.classList.remove("hidden");
    }
  }

  function openMemoryModal() {
    memoryInput.value = "";
    memoryCategory.value = "";
    memoryFilter = "all";
    memoryError.classList.add("hidden");
    memoryModal.classList.remove("hidden");
    loadMemories();
    memoryInput.focus();
  }

  function closeMemoryModal() {
    memoryModal.classList.add("hidden");
  }

  async function addMemory() {
    const text = memoryInput.value.trim();
    if (!text) {
      memoryError.textContent = "Memory cannot be empty.";
      memoryError.classList.remove("hidden");
      return;
    }
    memoryAdd.disabled = true;
    try {
      const category = memoryCategory.value;
      const res = await fetch("/api/memories", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, category }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      memoryInput.value = "";
      memoryCategory.value = "";
      memoryError.classList.add("hidden");
      renderMemories(data.memories);
    } catch (err) {
      memoryError.textContent = `Could not save memory: ${err.message}`;
      memoryError.classList.remove("hidden");
    } finally {
      memoryAdd.disabled = false;
    }
  }

  async function deleteMemory(text) {
    memoryError.classList.add("hidden");
    try {
      const res = await fetch("/api/memories/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      renderMemories(data.memories);
    } catch (err) {
      memoryError.textContent = `Could not delete memory: ${err.message}`;
      memoryError.classList.remove("hidden");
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
  micBtn.addEventListener("click", () => {
    micPressed = true;
    listenMessage();
  });
  voiceBtn.addEventListener("click", () => {
    voiceEnabled = !voiceEnabled;
    localStorage.setItem("knox.voice", voiceEnabled ? "1" : "0");
    updateVoiceButton();
  });
  resetBtn.addEventListener("click", resetSession);

  promptBtn.addEventListener("click", openPromptModal);
  promptCancel.addEventListener("click", closePromptModal);
  promptClose.addEventListener("click", closePromptModal);
  promptSave.addEventListener("click", savePrompt);
  promptModal.addEventListener("click", (e) => {
    if (e.target === promptModal) closePromptModal();
  });

  memoryBtn.addEventListener("click", openMemoryModal);
  memoryClose.addEventListener("click", closeMemoryModal);
  memoryDone.addEventListener("click", closeMemoryModal);
  memoryAdd.addEventListener("click", addMemory);
  memoryInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      addMemory();
    }
  });
  memoryModal.addEventListener("click", (e) => {
    if (e.target === memoryModal) closeMemoryModal();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!promptModal.classList.contains("hidden")) closePromptModal();
    if (!memoryModal.classList.contains("hidden")) closeMemoryModal();
  });

  // ---------- Boot ----------
  window.mic_pressed = mic_pressed;
  updateVoiceButton();
  loadState();
  inputEl.focus();
})();
