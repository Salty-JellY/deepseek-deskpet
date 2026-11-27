"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  let token = "", revision = 0, currentDevice = "", known = [], dirty = false, audioUrl = null, busy = false;
  let previewId = 0, previewBusy = false, previewController = null;
  const fields = ["assistant-name", "persona", "thinking", "reply-limit", "todo-read", "todo-write", "alarm-read", "alarm-write"];

  function message(text = "") { $("page-message").textContent = text; }
  function status(title, detail) { $("save-status").textContent = title; $("status-detail").textContent = detail; }
  function count() { $("persona-count").textContent = `${$("persona").value.length} / 2000`; }
  function stopAudio() {
    previewId++; previewController?.abort(); previewController = null; previewBusy = false;
    $("preview-button").disabled = busy;
    $("voice-audio").pause(); $("voice-audio").removeAttribute("src"); $("voice-audio").hidden = true;
    if (audioUrl) URL.revokeObjectURL(audioUrl);
    audioUrl = null;
  }
  function lock(locked) {
    busy = locked;
    for (const id of ["load-device", "logout", "device-id", ...fields, "preview-text"]) $(id).disabled = locked;
    for (const radio of document.querySelectorAll('input[name="voice"]')) radio.disabled = locked;
    const mismatched = !currentDevice || $("device-id").value.trim() !== currentDevice;
    for (const id of ["save-button", "reset-defaults", "clear-memory"]) $(id).disabled = locked || mismatched;
    $("preview-button").disabled = locked || previewBusy;
  }
  async function request(path, options = {}) {
    const response = await fetch(`/api/manage${path}`, {
      ...options, cache: "no-store", credentials: "omit",
      headers: { "Authorization": `Bearer ${token}`, ...(options.body ? { "Content-Type": "application/json" } : {}) }
    });
    if (!response.ok) {
      let detail = "请求失败，请稍后再试";
      try { const body = await response.json(); detail = typeof body.detail === "string" ? body.detail : "设置格式不正确，请检查内容"; } catch (_) {}
      if (response.status === 401 && !$("settings-panel").hidden) { logout(); $("login-message").textContent = "口令已失效，请重新输入。"; }
      throw new Error(detail);
    }
    return response;
  }
  function devicePath(path) { return `${path}?device_id=${encodeURIComponent(currentDevice)}`; }
  function profile() {
    return {
      name: $("assistant-name").value.trim(), persona: $("persona").value,
      voice_id: document.querySelector('input[name="voice"]:checked').value,
      thinking: $("thinking").checked, reply_limit: Number($("reply-limit").value),
      todo_read: $("todo-read").checked, todo_write: $("todo-write").checked,
      alarm_read: $("alarm-read").checked, alarm_write: $("alarm-write").checked
    };
  }
  function fill(state) {
    const p = state.profile;
    revision = state.revision; currentDevice = state.device_id;
    $("settings-form").hidden = false;
    $("device-id").value = currentDevice;
    $("assistant-name").value = p.name; $("persona").value = p.persona;
    document.querySelector(`input[name="voice"][value="${p.voice_id}"]`).checked = true;
    $("thinking").checked = p.thinking; $("reply-limit").value = p.reply_limit;
    $("todo-read").checked = p.todo_read; $("todo-write").checked = p.todo_write;
    $("alarm-read").checked = p.alarm_read; $("alarm-write").checked = p.alarm_write;
    dirty = false; count(); stopAudio();
    const online = known.find((item) => item.device_id === currentDevice)?.online;
    $("device-status").textContent = online ? "设备已连接" : "设备当前离线，也可保存设置";
    status("设置已加载", "保存后从下一次对话生效"); message();
  }
  function changed() {
    dirty = true; count(); status("有未保存的修改", "保存后从下一次对话生效");
  }
  async function loadDevice() {
    if (busy) return;
    const target = $("device-id").value.trim();
    if (!target) return message("请选择或输入设备 ID");
    if (dirty && !window.confirm("加载设备会放弃尚未保存的修改，继续吗？")) return;
    lock(true);
    try {
      const response = await request(`/profile?device_id=${encodeURIComponent(target)}`);
      fill(await response.json());
    } catch (error) { message(error.message); }
    finally { lock(false); }
  }
  function logout() {
    token = ""; dirty = false; currentDevice = ""; stopAudio();
    $("settings-panel").hidden = true; $("login-panel").hidden = false; $("password").value = "";
    $("settings-form").reset(); $("login-message").textContent = ""; $("password").focus();
    $("settings-form").hidden = true;
  }
  $("login-form").addEventListener("submit", async (event) => {
    event.preventDefault(); token = $("password").value.trim(); $("login-button").disabled = true;
    $("login-message").textContent = "";
    try {
      const overview = await (await request("/overview")).json(); known = overview.devices;
      $("device-options").replaceChildren();
      for (const item of known) { const option = document.createElement("option"); option.value = item.device_id; option.label = item.online ? "已连接" : "离线"; $("device-options").append(option); }
      $("model-name").textContent = overview.model;
      $("password").value = ""; $("login-panel").hidden = true; $("settings-panel").hidden = false;
      $("device-id").value = known[0]?.device_id || "";
      if (known.length) await loadDevice();
      else { $("settings-form").hidden = true; message("尚无已连接设备，请输入设备 ID 后点击加载。"); }
    } catch (error) { token = ""; $("login-message").textContent = error.message; }
    finally { $("login-button").disabled = false; }
  });
  $("load-device").addEventListener("click", async () => { await loadDevice(); if (currentDevice) $("settings-form").hidden = false; });
  $("device-id").addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); $("load-device").click(); } });
  $("device-id").addEventListener("input", () => { lock(false); if ($("device-id").value.trim() !== currentDevice) $("device-status").textContent = "点击加载以切换设备"; });
  $("logout").addEventListener("click", () => { if (!dirty || window.confirm("退出会放弃未保存的修改，继续吗？")) logout(); });
  for (const id of fields) $(id).addEventListener("input", changed);
  for (const radio of document.querySelectorAll('input[name="voice"]')) radio.addEventListener("change", () => { changed(); stopAudio(); });

  $("settings-form").addEventListener("submit", async (event) => {
    event.preventDefault(); if (busy || !currentDevice) return;
    if ($("device-id").value.trim() !== currentDevice) return message("请先点击加载，确认要修改的设备。");
    lock(true); message();
    try {
      const state = await (await request(devicePath("/profile"), { method: "PUT", body: JSON.stringify({ ...profile(), revision }) })).json();
      fill(state); status("已保存", "下一次对话生效，近期记忆已清空");
    } catch (error) { message(error.message); }
    finally { lock(false); }
  });
  $("reset-defaults").addEventListener("click", async () => {
    if (busy || !window.confirm("恢复这台设备的默认人设、声音和能力设置，并清空近期对话？")) return;
    lock(true); message();
    try { fill(await (await request(devicePath("/profile/reset"), { method: "POST", body: JSON.stringify({ revision }) })).json()); status("已恢复默认", "下一次对话生效，近期记忆已清空"); }
    catch (error) { message(error.message); } finally { lock(false); }
  });
  $("clear-memory").addEventListener("click", async () => {
    if (busy) return; lock(true); message();
    try {
      const state = await (await request(devicePath("/memory/clear"), { method: "POST", body: JSON.stringify({ revision }) })).json();
      revision = state.revision;
      status(dirty ? "有未保存的修改" : "近期对话已清空", dirty ? "对话已清空，设置修改尚未保存" : "下一次对话将重新开始");
    } catch (error) { message(error.message); } finally { lock(false); }
  });
  $("preview-button").addEventListener("click", async () => {
    const text = $("preview-text").value.trim(); if (!text) { $("preview-message").textContent = "先写一句想听的话吧。"; return; }
    const voice = document.querySelector('input[name="voice"]:checked').value;
    stopAudio(); const id = ++previewId; previewController = new AbortController(); previewBusy = true;
    $("preview-button").disabled = true; $("preview-message").textContent = "正在生成试听……";
    try {
      const response = await request("/voice-preview", { method: "POST", signal: previewController.signal, body: JSON.stringify({ voice_id: voice, text }) });
      const blob = await response.blob(); if (id !== previewId) return;
      audioUrl = URL.createObjectURL(blob); $("voice-audio").src = audioUrl; $("voice-audio").hidden = false;
      $("preview-message").textContent = `${voice === "stella" ? "海星 · 女声" : "暗潮 · 男声"}，如未自动播放，请点击播放。`;
      try { await $("voice-audio").play(); } catch (_) {}
    } catch (error) { if (id === previewId && error.name !== "AbortError") $("preview-message").textContent = error.message; }
    finally { if (id === previewId) { previewBusy = false; previewController = null; $("preview-button").disabled = busy; } }
  });
  window.addEventListener("beforeunload", (event) => { if (dirty) { event.preventDefault(); event.returnValue = ""; } });
})();
