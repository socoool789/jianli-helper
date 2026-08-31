const $ = (selector) => document.querySelector(selector);
const apiToken = document.querySelector('meta[name="resume-api-token"]')?.content || "";

const elements = {
  jd: $("#jd"), experience: $("#experience"), saveExperience: $("#save-experience"),
  outputDir: $("#output-dir"), generate: $("#generate"), loadCache: $("#load-cache"),
  saveSettings: $("#save-settings"), status: $("#status-message"), progress: $("#progress-bar"),
  error: $("#error-box"), warning: $("#warning-box"), result: $("#result-box"),
  docxPath: $("#docx-path"), pdfPath: $("#pdf-path"), pdfResult: $("#pdf-result"),
  codexStatus: $("#codex-status"), openDocx: $("#open-docx"), openPdf: $("#open-pdf"),
  openFolder: $("#open-folder"),
};

let activeJobId = null;
let pollTimer = null;

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      "X-Resume-Token": apiToken,
      ...(options.headers || {}),
    },
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = payload.error || {message: "请求失败。", action: "请稍后重试。"};
    throw new Error(`${error.message}\n${error.action}`);
  }
  return payload;
}

function showError(message) {
  elements.error.textContent = message;
  elements.error.classList.remove("hidden");
}

function resetMessages() {
  elements.error.classList.add("hidden");
  elements.warning.classList.add("hidden");
  elements.result.classList.add("hidden");
  elements.pdfResult.classList.add("hidden");
}

async function checkCodex() {
  const payload = await api("/api/status");
  if (payload.available) {
    elements.codexStatus.textContent = `Codex 已登录 · ${payload.version}`;
    elements.codexStatus.className = "status-chip ok";
  } else {
    elements.codexStatus.textContent = payload.error?.message || "Codex 不可用";
    elements.codexStatus.className = "status-chip error";
  }
}

elements.loadCache.addEventListener("click", async () => {
  try {
    const payload = await api("/api/experience");
    if (!payload.available) throw new Error("没有找到上次保存的经历。\n请先粘贴并保存一次经历。");
    elements.experience.value = payload.experience_text;
    elements.status.textContent = "已载入上次保存的经历";
  } catch (error) { showError(error.message); }
});

elements.saveSettings.addEventListener("click", async () => {
  try {
    const payload = await api("/api/settings", {method: "POST", body: JSON.stringify({output_dir: elements.outputDir.value})});
    elements.outputDir.value = payload.output_dir;
    elements.status.textContent = "输出目录已保存";
  } catch (error) { showError(error.message); }
});

elements.generate.addEventListener("click", async () => {
  resetMessages();
  if (!elements.jd.value.trim()) return showError("岗位 JD 不能为空。\n请粘贴岗位描述后再生成。");
  if (!elements.experience.value.trim()) return showError("个人经历不能为空。\n请粘贴经历，或载入上次保存的经历。");
  if (!elements.outputDir.value.trim()) return showError("输出目录不能为空。\n请输入一个可写的本地目录。");
  elements.generate.disabled = true;
  elements.progress.style.width = "1%";
  elements.status.textContent = "正在提交生成任务";
  try {
    const job = await api("/api/jobs", {
      method: "POST",
      body: JSON.stringify({
        jd: elements.jd.value,
        experience_mode: "pasted",
        experience_text: elements.experience.value,
        save_experience: elements.saveExperience.checked,
        output_dir: elements.outputDir.value,
      }),
    });
    activeJobId = job.job_id;
    pollJob();
  } catch (error) {
    elements.generate.disabled = false;
    showError(error.message);
  }
});

async function pollJob() {
  if (!activeJobId) return;
  try {
    const job = await api(`/api/jobs/${activeJobId}`);
    elements.progress.style.width = `${job.progress}%`;
    elements.status.textContent = job.status_message;
    if (job.state === "failed") {
      elements.generate.disabled = false;
      activeJobId = null;
      showError(`${job.error.message}\n${job.error.action}`);
      return;
    }
    if (job.state === "completed") {
      elements.generate.disabled = false;
      elements.result.classList.remove("hidden");
      elements.docxPath.textContent = job.docx_path;
      if (job.pdf_path) {
        elements.pdfResult.classList.remove("hidden");
        elements.pdfPath.textContent = job.pdf_path;
      }
      if (job.warnings?.length) {
        elements.warning.textContent = job.warnings.join("\n");
        elements.warning.classList.remove("hidden");
      }
      return;
    }
    pollTimer = window.setTimeout(pollJob, 900);
  } catch (error) {
    elements.generate.disabled = false;
    showError(error.message);
  }
}

async function openResult(kind) {
  try { await api(`/api/jobs/${activeJobId}/${kind === "folder" ? "open-folder" : `open/${kind}`}`, {method: "POST"}); }
  catch (error) { showError(error.message); }
}

elements.openDocx.addEventListener("click", () => openResult("docx"));
elements.openPdf.addEventListener("click", () => openResult("pdf"));
elements.openFolder.addEventListener("click", () => openResult("folder"));

checkCodex().catch((error) => {
  elements.codexStatus.textContent = "Codex 状态检查失败";
  elements.codexStatus.className = "status-chip error";
  showError(error.message);
});
