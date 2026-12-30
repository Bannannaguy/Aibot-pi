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
  const blurtBtn = $("blurtBtn");
  const cameraBtn = $("cameraBtn");
  const micBtn = $("micBtn");
  const recBar = $("recBar");
  const recCancel = $("recCancel");
  const recVad = $("recVad");
  const recLabel = $("recLabel");
  const levelFill = $("levelFill");
  const recTime = $("recTime");
  const blurtFeed = $("blurtFeed");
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

  const cameraModal = $("cameraModal");
  const cameraPreview = $("cameraPreview");
  const cameraPlaceholder = $("cameraPlaceholder");
  const cameraStatus = $("cameraStatus");
  const cameraError = $("cameraError");
  const cameraLiveBtn = $("cameraLiveBtn");
  const cameraSnapshotBtn = $("cameraSnapshotBtn");
  const cameraSaveBtn = $("cameraSaveBtn");
  const cameraClose = $("cameraClose");
  const cameraDone = $("cameraDone");

  const MEMORY_CATEGORIES = [
    { key: "short_term", label: "SHORT-TERM" },
    { key: "personal", label: "PERSONAL" },
    { key: "preferences", label: "PREFERENCES" },
    { key: "routine", label: "ROUTINE" },
    { key: "projects", label: "PROJECTS" },
    { key: "work", label: "WORK" },
    { key: "education", label: "EDUCATION" },
    { key: "family", label: "FAMILY" },
    { key: "relationships", label: "RELATIONSHIPS" },
    { key: "pets", label: "PETS" },
    { key: "health", label: "HEALTH" },
    { key: "location", label: "LOCATION" },
    { key: "hobbies", label: "HOBBIES" },
    { key: "goals", label: "GOALS" },
    { key: "skills", label: "SKILLS" },
    { key: "technology", label: "TECHNOLOGY" },
    { key: "devices", label: "DEVICES" },
    { key: "possessions", label: "POSSESSIONS" },
    { key: "important_dates", label: "IMPORTANT DATES" },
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
  let speechTextBuffer = "";
  let memoryItems = [];
  let memoryFilter = "all";
  let moodPollTimer = null;
  let moodPollCount = 0;

  // Browser microphone recording state.
  let mediaRecorder = null;
  let mediaStream = null;
  let audioContext = null;
  let analyser = null;
  let levelRaf = null;
  let recordChunks = [];
  let recordCancelled = false;
  let recordNoSpeechCancelled = false;
  let recordStartTime = 0;
  let recordTimer = null;
  let vadStartPerf = 0;

  // Browser-side voice activity detection (VAD). It watches the microphone
  // RMS level against an adaptive noise floor so silence is not uploaded,
  // and automatically stops recording after a short pause once speech ends.
  let vadEnabled = localStorage.getItem("knox.vad") !== "0";
  let vadSpeaking = false;
  let vadHasSpeech = false;
  let vadSpeechMs = 0;
  let vadSilenceMs = 0;
  let vadNoiseFloor = 0.012;
  const VAD_SPEECH_START_MS = 120;
  const VAD_SILENCE_STOP_MS = 1100;
  const VAD_MAX_WAIT_MS = 8000;

  // Blurt polling / toggle state.
  let blurtEnabled = true;
  let blurtClickTimer = null;

  // Camera preview state.
  let cameraModalOpen = false;
  let cameraLive = true;
  let cameraTimer = null;
  let cameraImage = "";
  let cameraBusy = false;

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
      "<p>CHANNEL OPEN. BEGIN THE SCENE.</p>" +
      '<p class="small">Ask Knox about a project, describe what you are working on, or just start talking.<br>' +
      "Edit the SYSTEM PROMPT to change Knox's base instructions.</p>";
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

  function stopSpeech() {
    speechTextBuffer = "";
    // Barge-in: interrupt any current/queued Piper speech.
    fetch("/api/voice/stop", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    }).catch(() => {});
  }

  function flushSpeechSentences(force = false) {
    if (!voiceEnabled || recording) {
      speechTextBuffer = "";
      return;
    }

    while (!force) {
      const match = speechTextBuffer.match(/^(.*?[.!?])(?:\s+|$)/s);
      if (!match) break;
      speechTextBuffer = speechTextBuffer.slice(match[0].length);
      speakReply(match[1].trim());
    }
    if (force && speechTextBuffer.trim()) {
      speakReply(speechTextBuffer.trim());
      speechTextBuffer = "";
    }
  }

  function queueSpeechChunk(text) {
    speechTextBuffer += text;
    flushSpeechSentences(false);
  }

  function speakReply(text) {
    if (!voiceEnabled || recording) return;
    // Fire-and-forget: speak in the background so the chat stays responsive.
    fetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    }).catch(() => {});
  }

  function setServerRecording(active) {
    fetch("/api/voice/recording", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ recording: Boolean(active) }),
    }).catch(() => {});
  }

  // ---------- Browser microphone ----------
  function pickMimeType() {
    if (typeof MediaRecorder === "undefined" || !MediaRecorder.isTypeSupported) {
      return "";
    }
    const candidates = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/mp4",
    ];
    for (const type of candidates) {
      if (MediaRecorder.isTypeSupported(type)) return type;
    }
    return "";
  }

  function updateVadButton() {
    if (!recVad) return;
    recVad.textContent = `VAD: ${vadEnabled ? "ON" : "OFF"}`;
    recVad.classList.toggle("active", vadEnabled);
  }

  function showNoSpeechStatus() {
    statusDot.className = "dot";
    statusText.textContent = "NO SPEECH DETECTED";
    setTimeout(() => {
      if (!busy && !recording) {
        statusDot.className = "dot";
        statusText.textContent = "ONLINE";
      }
    }, 1800);
  }

  function cleanupRecordingUI() {
    if (levelRaf !== null) {
      cancelAnimationFrame(levelRaf);
      levelRaf = null;
    }
    if (recordTimer !== null) {
      clearInterval(recordTimer);
      recordTimer = null;
    }
    if (audioContext) {
      try {
        audioContext.close();
      } catch (_) {}
      audioContext = null;
    }
    analyser = null;
    if (mediaStream) {
      for (const track of mediaStream.getTracks()) {
        try {
          track.stop();
        } catch (_) {}
      }
      mediaStream = null;
    }
    mediaRecorder = null;
    recording = false;
    recordCancelled = false;
    recordNoSpeechCancelled = false;
    vadSpeaking = false;
    vadHasSpeech = false;
    vadSpeechMs = 0;
    vadSilenceMs = 0;
    vadNoiseFloor = 0.012;
    vadStartPerf = 0;
    recLabel.textContent = "REC";
    recLabel.classList.remove("speech");
    recBar.classList.add("hidden");
    recCancel.disabled = false;
    micBtn.classList.remove("listening");
    micBtn.textContent = "MIC";
    micBtn.disabled = false;
    levelFill.style.width = "0%";
    recTime.textContent = "0.0s";
    setServerRecording(false);
    if (!busy) {
      statusDot.className = "dot";
      statusText.textContent = "ONLINE";
    }
  }

  function drawLevelMeter() {
    if (!analyser) return;
    const samples = new Uint8Array(analyser.fftSize);
    let lastFrame = performance.now();
    const step = (now) => {
      if (!recording || !analyser) return;
      const deltaMs = Math.min(120, Math.max(0, now - lastFrame));
      lastFrame = now;
      analyser.getByteTimeDomainData(samples);
      let sum = 0;
      for (let i = 0; i < samples.length; i++) {
        const value = (samples[i] - 128) / 128;
        sum += value * value;
      }
      const rms = Math.sqrt(sum / samples.length);
      const pct = Math.max(2, Math.min(100, Math.round(rms * 320)));
      levelFill.style.width = `${pct}%`;
      if (vadEnabled && updateVad(rms, deltaMs, now)) return;
      levelRaf = requestAnimationFrame(step);
    };
    levelRaf = requestAnimationFrame(step);
  }

  function updateVad(rms, deltaMs, now) {
    // Adaptive threshold: track quiet-room noise slowly while not speaking.
    let threshold = Math.max(0.018, vadNoiseFloor * 2.6);
    if (!vadSpeaking) {
      if (rms < threshold) {
        vadNoiseFloor = Math.min(0.08, Math.max(0.004, vadNoiseFloor * 0.94 + rms * 0.06));
        threshold = Math.max(0.018, vadNoiseFloor * 2.6);
      }
      if (rms > threshold) {
        vadSpeechMs += deltaMs;
      } else {
        vadSpeechMs = Math.max(0, vadSpeechMs - deltaMs * 1.5);
      }
      if (vadSpeechMs >= VAD_SPEECH_START_MS) {
        vadSpeaking = true;
        vadHasSpeech = true;
        vadSilenceMs = 0;
        vadSpeechMs = 0;
        recLabel.textContent = "SPEAKING";
        recLabel.classList.add("speech");
        return false;
      }
      if (!vadHasSpeech && now - vadStartPerf >= VAD_MAX_WAIT_MS) {
        recordNoSpeechCancelled = true;
        recLabel.textContent = "NO SPEECH";
        cancelRecording();
        return true;
      }
      return false;
    }

    // While speaking, require a longer quiet gap (with hysteresis) before
    // auto-stopping so natural pauses do not cut the user off.
    const releaseThreshold = threshold * 0.55;
    if (rms < releaseThreshold) {
      vadSilenceMs += deltaMs;
    } else {
      vadSilenceMs = 0;
    }
    if (vadSilenceMs >= VAD_SILENCE_STOP_MS) {
      recLabel.textContent = "DONE";
      stopRecording();
      return true;
    }
    return false;
  }

  async function startRecording() {
    if (recording || busy) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      addMessage("assistant", "Microphone capture is not supported by this browser.", {
        error: true,
      });
      return;
    }
    if (typeof MediaRecorder === "undefined") {
      addMessage("assistant", "MediaRecorder is not supported by this browser.", {
        error: true,
      });
      return;
    }
    stopSpeech();
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch (err) {
      addMessage("assistant", `Microphone unavailable: ${err.message}`, { error: true });
      return;
    }

    recording = true;
    recordCancelled = false;
    recordNoSpeechCancelled = false;
    vadSpeaking = false;
    vadHasSpeech = false;
    vadSpeechMs = 0;
    vadSilenceMs = 0;
    vadNoiseFloor = 0.012;
    vadStartPerf = performance.now();
    recordChunks = [];
    recordStartTime = Date.now();
    setServerRecording(true);

    updateVadButton();
    recLabel.textContent = "REC";
    recLabel.classList.remove("speech");
    micBtn.textContent = "STOP";
    micBtn.classList.add("listening");
    recBar.classList.remove("hidden");
    statusDot.className = "dot busy";
    statusText.textContent = "RECORDING...";
    recTime.textContent = "0.0s";

    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      audioContext = new AudioCtx();
      const source = audioContext.createMediaStreamSource(mediaStream);
      analyser = audioContext.createAnalyser();
      analyser.fftSize = 1024;
      source.connect(analyser);
      drawLevelMeter();
    } catch (_) {
      // The level meter is optional; recording still works without it.
    }

    recordTimer = setInterval(() => {
      const seconds = (Date.now() - recordStartTime) / 1000;
      recTime.textContent = `${seconds.toFixed(1)}s`;
    }, 100);

    const mimeType = pickMimeType();
    try {
      mediaRecorder = mimeType
        ? new MediaRecorder(mediaStream, { mimeType })
        : new MediaRecorder(mediaStream);
    } catch (_) {
      mediaRecorder = new MediaRecorder(mediaStream);
    }
    mediaRecorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) recordChunks.push(event.data);
    };
    mediaRecorder.onerror = (event) => {
      addMessage("assistant", `Recording error: ${event.error || "unknown"}`, {
        error: true,
      });
      cleanupRecordingUI();
    };
    mediaRecorder.onstop = () => {
      finishRecording();
    };
    mediaRecorder.start();
  }

  function stopRecording() {
    if (!recording || !mediaRecorder) return;
    micBtn.disabled = true;
    try {
      if (mediaRecorder.state !== "inactive") mediaRecorder.stop();
    } catch (_) {
      cleanupRecordingUI();
    }
  }

  function cancelRecording() {
    if (!recording) return;
    recordCancelled = true;
    try {
      if (mediaRecorder && mediaRecorder.state !== "inactive") {
        mediaRecorder.stop();
      } else {
        cleanupRecordingUI();
      }
    } catch (_) {
      cleanupRecordingUI();
    }
  }

  async function finishRecording() {
    const cancelled = recordCancelled;
    const noSpeech = recordNoSpeechCancelled;
    const chunks = recordChunks.slice();
    const mime = (mediaRecorder && mediaRecorder.mimeType) || "audio/webm";
    cleanupRecordingUI();
    if (noSpeech) {
      showNoSpeechStatus();
      return;
    }
    if (cancelled || !chunks.length) return;

    const blob = new Blob(chunks, { type: mime || chunks[0].type || "audio/webm" });
    const type = blob.type || "audio/webm";
    let ext = "webm";
    if (type.includes("wav")) ext = "wav";
    else if (type.includes("mp4") || type.includes("m4a")) ext = "m4a";
    else if (type.includes("ogg")) ext = "ogg";

    statusDot.className = "dot busy";
    statusText.textContent = "TRANSCRIBING...";
    let heard = "";
    try {
      const form = new FormData();
      form.append("audio", blob, `recording.${ext}`);
      const res = await fetch("/api/voice/transcribe", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      heard = (data.text || "").trim();
      if (!heard) {
        showNoSpeechStatus();
        return;
      }
    } catch (err) {
      cleanupRecordingUI();
      statusDot.className = "dot";
      statusText.textContent = "ONLINE";
      addMessage("assistant", `Voice input failed: ${err.message}`, { error: true });
      return;
    } finally {
      if (!busy && !recording && statusText.textContent === "TRANSCRIBING...") {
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

  // ---------- Spontaneous blurts ----------
  function updateBlurtButton() {
    blurtBtn.textContent = `BLURT: ${blurtEnabled ? "ON" : "OFF"}`;
    blurtBtn.classList.toggle("active", blurtEnabled);
  }

  async function toggleBlurt() {
    try {
      const res = await fetch("/api/blurt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "toggle" }),
      });
      const data = await res.json();
      if (res.ok && typeof data.enabled === "boolean") {
        blurtEnabled = data.enabled;
        updateBlurtButton();
      }
    } catch (_) {}
  }

  async function triggerBlurt() {
    try {
      await fetch("/api/blurt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "trigger" }),
      });
    } catch (_) {}
  }

  function showBlurt(text) {
    if (!text) return;
    const toast = document.createElement("div");
    toast.className = "blurt-toast";
    toast.title = "Click to dismiss";
    const label = document.createElement("span");
    label.className = "blurt-label";
    label.textContent = "KNOX // SPONTANEOUS";
    const body = document.createElement("span");
    body.className = "blurt-text";
    body.textContent = text;
    toast.appendChild(label);
    toast.appendChild(body);
    toast.addEventListener("click", () => toast.remove());
    blurtFeed.appendChild(toast);
    while (blurtFeed.children.length > 3) blurtFeed.firstElementChild.remove();
    setTimeout(() => toast.remove(), 20000);
  }

  async function pollBlurts() {
    try {
      const res = await fetch("/api/blurts", { cache: "no-store" });
      if (res.ok) {
        const data = await res.json();
        if (typeof data.enabled === "boolean") {
          blurtEnabled = data.enabled;
          updateBlurtButton();
        }
        for (const item of data.blurts || []) showBlurt(item.text);
      }
    } catch (_) {}
    setTimeout(pollBlurts, 4000);
  }

  // ---------- Camera ----------
  function setCameraStatus(message, isError = false) {
    cameraStatus.textContent = message;
    cameraStatus.classList.toggle("error", Boolean(isError));
  }

  function stopCameraLoop() {
    if (cameraTimer !== null) {
      clearInterval(cameraTimer);
      cameraTimer = null;
    }
  }

  function updateCameraLiveButton() {
    cameraLiveBtn.textContent = `LIVE: ${cameraLive ? "ON" : "OFF"}`;
    cameraLiveBtn.classList.toggle("active", cameraLive);
  }

  async function fetchCameraFrame() {
    if (!cameraModalOpen || cameraBusy) return false;
    cameraBusy = true;
    try {
      const res = await fetch("/api/camera/snapshot", { cache: "no-store" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      if (data.image) {
        cameraImage = data.image;
        cameraPreview.src = data.image;
        cameraPreview.classList.add("has-image");
        cameraPlaceholder.classList.add("hidden");
        setCameraStatus("Live preview (RAM only).");
        return true;
      }
    } catch (err) {
      setCameraStatus(`Camera: ${err.message}`, true);
      stopCameraLoop();
    } finally {
      cameraBusy = false;
    }
    return false;
  }

  function startCameraLoop() {
    stopCameraLoop();
    if (!cameraLive || !cameraModalOpen) return;
    fetchCameraFrame();
    cameraTimer = setInterval(fetchCameraFrame, 900);
  }

  function openCameraModal() {
    cameraModalOpen = true;
    cameraLive = true;
    cameraImage = "";
    cameraPreview.removeAttribute("src");
    cameraPreview.classList.remove("has-image");
    cameraPlaceholder.classList.remove("hidden");
    cameraError.classList.add("hidden");
    cameraModal.classList.remove("hidden");
    updateCameraLiveButton();
    setCameraStatus("Starting preview...");
    startCameraLoop();
  }

  function closeCameraModal() {
    stopCameraLoop();
    cameraModalOpen = false;
    cameraModal.classList.add("hidden");
  }

  async function saveCameraImage() {
    if (!cameraImage) {
      const ok = await fetchCameraFrame();
      if (!ok || !cameraImage) return;
    }
    cameraSaveBtn.disabled = true;
    cameraError.classList.add("hidden");
    try {
      const res = await fetch("/api/camera/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ image: cameraImage }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      setCameraStatus(`Saved ${data.file} (${data.bytes} bytes).`);
    } catch (err) {
      cameraError.textContent = `Could not save image: ${err.message}`;
      cameraError.classList.remove("hidden");
    } finally {
      cameraSaveBtn.disabled = false;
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

  // Background memory classification and mood sentiment run in threads on the
  // server, so the page checks back every ~1.2 seconds while `pending` > 0.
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
    if (!text || busy || recording) return;

    // Barge-in: stop any speech that is currently playing or queued.
    stopSpeech();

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
            queueSpeechChunk(event.delta);
          }
        }
      }

      if (!full && !failed) {
        failed = true;
        reply.wrap.classList.add("error");
        reply.setContent("[empty response from model]");
      } else if (!failed) {
        reply.setContent(full, false);
        flushSpeechSentences(true);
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
      stopSpeech();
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
    if (recording) stopRecording();
    else startRecording();
  });
  recCancel.addEventListener("click", cancelRecording);
  recVad.addEventListener("click", () => {
    vadEnabled = !vadEnabled;
    localStorage.setItem("knox.vad", vadEnabled ? "1" : "0");
    updateVadButton();
    if (!vadEnabled) {
      vadSpeaking = false;
      recLabel.textContent = "REC";
      recLabel.classList.remove("speech");
    }
  });
  voiceBtn.addEventListener("click", () => {
    voiceEnabled = !voiceEnabled;
    localStorage.setItem("knox.voice", voiceEnabled ? "1" : "0");
    if (!voiceEnabled) stopSpeech();
    updateVoiceButton();
  });

  // Blurt button: single click toggles, double-click triggers immediately.
  blurtBtn.addEventListener("click", () => {
    if (blurtClickTimer !== null) {
      // Second click of a double-click; let dblclick handle it.
      clearTimeout(blurtClickTimer);
      blurtClickTimer = null;
      return;
    }
    blurtClickTimer = setTimeout(() => {
      blurtClickTimer = null;
      toggleBlurt();
    }, 230);
  });
  blurtBtn.addEventListener("dblclick", (e) => {
    e.preventDefault();
    if (blurtClickTimer !== null) {
      clearTimeout(blurtClickTimer);
      blurtClickTimer = null;
    }
    triggerBlurt();
  });

  cameraBtn.addEventListener("click", openCameraModal);
  cameraClose.addEventListener("click", closeCameraModal);
  cameraDone.addEventListener("click", closeCameraModal);
  cameraModal.addEventListener("click", (e) => {
    if (e.target === cameraModal) closeCameraModal();
  });
  cameraLiveBtn.addEventListener("click", () => {
    cameraLive = !cameraLive;
    updateCameraLiveButton();
    if (cameraLive) startCameraLoop();
    else stopCameraLoop();
  });
  cameraSnapshotBtn.addEventListener("click", async () => {
    cameraLive = false;
    stopCameraLoop();
    updateCameraLiveButton();
    const ok = await fetchCameraFrame();
    if (ok) setCameraStatus("Snapshot frozen in memory. Use SAVE to write it.");
  });
  cameraSaveBtn.addEventListener("click", saveCameraImage);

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
    // Esc cancels an active microphone recording first.
    if (recording) {
      e.preventDefault();
      cancelRecording();
      return;
    }
    if (!cameraModal.classList.contains("hidden")) closeCameraModal();
    if (!promptModal.classList.contains("hidden")) closePromptModal();
    if (!memoryModal.classList.contains("hidden")) closeMemoryModal();
  });

  // ---------- Boot ----------
  window.mic_pressed = mic_pressed;
  updateVoiceButton();
  updateVadButton();
  updateBlurtButton();
  loadState();
  pollBlurts();
  inputEl.focus();
})();
