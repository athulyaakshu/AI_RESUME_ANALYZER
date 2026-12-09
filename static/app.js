const tabUpload = document.getElementById("tabUpload");
const tabPaste = document.getElementById("tabPaste");
const panelUpload = document.getElementById("panelUpload");
const panelPaste = document.getElementById("panelPaste");

const dropZone = document.getElementById("dropZone");
const resumeFileInput = document.getElementById("resumeFile");
const filePill = document.getElementById("filePill");
const fileNameLabel = document.getElementById("fileNameLabel");
const clearFileBtn = document.getElementById("clearFileBtn");

const resumeTextInput = document.getElementById("resumeText");
const targetRoleInput = document.getElementById("targetRole");
const jobDescriptionInput = document.getElementById("jobDescription");
const providerSelect = document.getElementById("providerSelect");
const apiKeyInput = document.getElementById("apiKeyInput");

const analyzeForm = document.getElementById("analyzeForm");
const analyzeBtn = document.getElementById("analyzeBtn");
const errorBox = document.getElementById("errorBox");

const emptyState = document.getElementById("emptyState");
const loadingState = document.getElementById("loadingState");
const resultsDashboard = document.getElementById("resultsDashboard");
const resultsSection = document.getElementById("resultsSection");

const btnSample = document.getElementById("btnSample");
const btnViewPrompt = document.getElementById("btnViewPrompt");
const promptModal = document.getElementById("promptModal");
const closePromptModal = document.getElementById("closePromptModal");
const systemPromptPre = document.getElementById("systemPromptPre");
const userPromptPre = document.getElementById("userPromptPre");
const copyPromptBtn = document.getElementById("copyPromptBtn");

const btnDownloadJson = document.getElementById("btnDownloadJson");
const btnPrintReport = document.getElementById("btnPrintReport");
const toastEl = document.getElementById("toast");

const coachForm = document.getElementById("coachForm");
const coachQuestionInput = document.getElementById("coachQuestionInput");
const coachSendBtn = document.getElementById("coachSendBtn");
const coachResponses = document.getElementById("coachResponses");

let activeInputMode = "upload";
let lastAnalysisResult = null;
let lastExtractedText = "";
let activeJobTierFilter = "ALL";
let cachedPrompts = null;
let toastTimer = null;

function showToast(message) {
  if (!toastEl) return;
  toastEl.textContent = message;
  toastEl.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastEl.classList.add("hidden");
  }, 2400);
}

function setInputMode(mode) {
  activeInputMode = mode;
  const isUpload = mode === "upload";
  tabUpload.classList.toggle("active", isUpload);
  tabPaste.classList.toggle("active", !isUpload);
  tabUpload.setAttribute("aria-selected", String(isUpload));
  tabPaste.setAttribute("aria-selected", String(!isUpload));
  panelUpload.classList.toggle("hidden", !isUpload);
  panelPaste.classList.toggle("hidden", isUpload);
}

tabUpload.addEventListener("click", () => setInputMode("upload"));
tabPaste.addEventListener("click", () => setInputMode("paste"));

document.querySelectorAll(".preset-chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    const role = chip.dataset.role || "";
    targetRoleInput.value = role;
    showToast(`Target role set to ${role}`);
  });
});

function updateFileSelection(file) {
  if (!file) {
    resumeFileInput.value = "";
    filePill.classList.add("hidden");
    fileNameLabel.textContent = "";
    return;
  }
  const sizeKb = Math.max(1, Math.round(file.size / 1024));
  fileNameLabel.textContent = `${file.name} (${sizeKb} KB)`;
  filePill.classList.remove("hidden");
}

resumeFileInput.addEventListener("change", () => {
  updateFileSelection(resumeFileInput.files[0] || null);
});

clearFileBtn.addEventListener("click", () => updateFileSelection(null));

dropZone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropZone.classList.add("dragover");
});

dropZone.addEventListener("dragleave", () => {
  dropZone.classList.remove("dragover");
});

dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropZone.classList.remove("dragover");
  const files = e.dataTransfer?.files;
  if (files && files.length > 0) {
    resumeFileInput.files = files;
    updateFileSelection(files[0]);
  }
});

// Result tabs
document.querySelectorAll(".res-tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".res-tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".res-pane").forEach((p) => p.classList.add("hidden"));
    btn.classList.add("active");
    const target = document.getElementById(btn.dataset.target);
    if (target) {
      target.classList.remove("hidden");
      target.classList.remove("animate-in");
      void target.offsetWidth;
      target.classList.add("animate-in");
    }
  });
});

function showError(msg) {
  if (!msg) {
    errorBox.classList.add("hidden");
    errorBox.textContent = "";
    return;
  }
  errorBox.textContent = msg;
  errorBox.classList.remove("hidden");
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function verdictClass(score) {
  if (score >= 80) return "badge-success";
  if (score >= 65) return "badge-info";
  if (score >= 50) return "badge-warn";
  return "badge-danger";
}

function readinessBadgeClass(tier) {
  if (tier === "Ready Now") return "badge-success";
  if (tier === "Strong Contender") return "badge-indigo";
  return "badge-warn";
}

function animateScoreNumber(el, targetScore) {
  const duration = 650;
  const start = performance.now();
  function tick(now) {
    const progress = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - progress, 3);
    el.textContent = String(Math.round(targetScore * eased));
    if (progress < 1) {
      requestAnimationFrame(tick);
    }
  }
  requestAnimationFrame(tick);
}

function renderJobsList(jobs) {
  const filtered =
    activeJobTierFilter === "ALL"
      ? jobs
      : jobs.filter((j) => (j.readiness_tier || "") === activeJobTierFilter);

  const container = document.getElementById("jobsList");
  if (!filtered.length) {
    container.innerHTML = `<p class="muted">No roles match the '${escapeHtml(activeJobTierFilter)}' filter. Select 'All Roles' to see all recommendations.</p>`;
    return;
  }

  container.innerHTML = filtered
    .map((job, idx) => {
      const matched = (job.matched_skills || []).map((s) => `<span class="chip chip-match">${escapeHtml(s)}</span>`).join("");
      const gaps = (job.skills_to_add || []).map((s) => `<span class="chip chip-gap">+ ${escapeHtml(s)}</span>`).join("");
      const focus = (job.interview_focus || []).map((f) => `<span class="chip chip-focus">${escapeHtml(f)}</span>`).join("");
      const links = job.search_links || {};
      const tier = job.readiness_tier || "Strong Contender";
      const pct = Math.max(0, Math.min(100, Number(job.match_percent || 0)));

      return `
        <article class="job-card">
          <div class="job-top">
            <div>
              <h4 class="job-title">${escapeHtml(job.title)}</h4>
              <div class="job-sub">
                <span class="badge ${readinessBadgeClass(tier)}">${escapeHtml(tier)}</span>
                ${job.market_demand ? `<span class="badge badge-cyan">Demand: ${escapeHtml(job.market_demand)}</span>` : ""}
                <span>${escapeHtml(job.category || "")} &bull; ${escapeHtml(job.seniority || "")}</span>
              </div>
            </div>
            <span class="match-badge">${pct}% Match</span>
          </div>

          <div class="job-match-bar">
            <div class="job-match-fill" style="width:${pct}%"></div>
          </div>

          <p class="job-why">${escapeHtml(job.why_it_fits)}</p>

          ${
            job.tailored_pitch
              ? `<div class="job-pitch-box">
                   <div><strong>AI Pitch:</strong> <span id="jobPitch-${idx}">${escapeHtml(job.tailored_pitch)}</span></div>
                   <button class="copy-mini" type="button" data-copy-pitch="${idx}">Copy</button>
                 </div>`
              : ""
          }

          <div class="job-skills-row">
            <div>
              <span class="mini-label">Matched Skills</span>
              <div class="chips-wrap">${matched || '<span class="muted small-note">Transferable background</span>'}</div>
            </div>
            <div>
              <span class="mini-label">Skills to Add</span>
              <div class="chips-wrap">${gaps || '<span class="muted small-note">Core requirements covered</span>'}</div>
            </div>
          </div>

          ${
            focus
              ? `<div style="margin-bottom: 12px;">
                   <span class="mini-label">Key Interview Topics</span>
                   <div class="chips-wrap">${focus}</div>
                 </div>`
              : ""
          }

          <div class="job-links">
            ${links.linkedin ? `<a class="job-link" href="${escapeHtml(links.linkedin)}" target="_blank" rel="noopener noreferrer">LinkedIn ↗</a>` : ""}
            ${links.indeed ? `<a class="job-link" href="${escapeHtml(links.indeed)}" target="_blank" rel="noopener noreferrer">Indeed ↗</a>` : ""}
            ${links.wellfound ? `<a class="job-link" href="${escapeHtml(links.wellfound)}" target="_blank" rel="noopener noreferrer">Wellfound ↗</a>` : ""}
            <button class="btn-target-role" type="button" data-target-role="${escapeHtml(job.title)}">Target This Role</button>
          </div>
        </article>
      `;
    })
    .join("");

  container.querySelectorAll("[data-copy-pitch]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = btn.getAttribute("data-copy-pitch");
      const text = document.getElementById(`jobPitch-${idx}`)?.textContent || "";
      if (!text) return;
      await navigator.clipboard.writeText(text);
      btn.textContent = "Copied ✓";
      showToast("Tailored job pitch copied");
      setTimeout(() => {
        btn.textContent = "Copy";
      }, 1400);
    });
  });

  container.querySelectorAll("[data-target-role]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const roleTitle = btn.getAttribute("data-target-role") || "";
      targetRoleInput.value = roleTitle;
      showToast(`Re-analyzing with target role: ${roleTitle}`);
      analyzeForm.dispatchEvent(new Event("submit"));
    });
  });
}

// Job filter chips
document.querySelectorAll(".filter-chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    document.querySelectorAll(".filter-chip").forEach((c) => c.classList.remove("active"));
    chip.classList.add("active");
    activeJobTierFilter = chip.dataset.tier || "ALL";
    if (lastAnalysisResult) {
      renderJobsList(lastAnalysisResult.suitable_jobs || []);
    }
  });
});

function renderResults(data) {
  lastAnalysisResult = data;
  if (data.extracted_text) {
    lastExtractedText = data.extracted_text;
  }

  const score = Math.max(0, Math.min(100, Number(data.overall_score || 0)));
  const ring = document.getElementById("scoreRingFill");
  const circumference = 2 * Math.PI * 52;
  ring.style.strokeDashoffset = String(circumference);

  requestAnimationFrame(() => {
    const offset = circumference - (score / 100) * circumference;
    ring.style.strokeDashoffset = String(offset);
  });

  animateScoreNumber(document.getElementById("overallScoreValue"), score);

  const verdictEl = document.getElementById("atsVerdictBadge");
  verdictEl.textContent = data.ats_verdict || "Evaluated";
  verdictEl.className = `badge ${verdictClass(score)}`;

  document.getElementById("levelBadge").textContent = data.detected_level || "Profile";
  document.getElementById("engineBadge").textContent = `Engine: ${data.engine || "local"}`;
  document.getElementById("candidateSummary").textContent = data.candidate_summary || "";

  const engineNote = document.getElementById("engineNote");
  if (data.engine_note) {
    engineNote.textContent = data.engine_note;
    engineNote.classList.remove("hidden");
  } else {
    engineNote.classList.add("hidden");
  }

  const skills = data.detected_skills || [];
  const improvements = data.improvements || [];
  const jobs = data.suitable_jobs || [];
  const topMatch = jobs.length ? `${jobs[0].match_percent}%` : "—";
  const quantPct = data.readability_stats ? `${data.readability_stats.quantified_percent}%` : "—";

  document.getElementById("kpiSkills").textContent = String(skills.length);
  document.getElementById("kpiImprovements").textContent = String(improvements.length);
  document.getElementById("kpiTopMatch").textContent = topMatch;
  document.getElementById("kpiQuantified").textContent = quantPct;

  // Strongest Signals & Red Flags
  const signals = data.strongest_signals || [];
  document.getElementById("strongestSignalsList").innerHTML = signals.length
    ? signals.map((s) => `<li>${escapeHtml(s)}</li>`).join("")
    : `<li>Baseline structure detected.</li>`;

  const flags = data.red_flags || [];
  document.getElementById("redFlagsList").innerHTML = flags.length
    ? flags.map((f) => `<li>${escapeHtml(f)}</li>`).join("")
    : `<li>No major recruiter red flags detected.</li>`;

  // Improvements
  document.getElementById("improvementCount").textContent = `${improvements.length} item${improvements.length === 1 ? "" : "s"}`;
  const impContainer = document.getElementById("improvementsList");
  impContainer.innerHTML = improvements.length
    ? improvements
        .map((item) => {
          const prio = (item.priority || "medium").toLowerCase();
          const badgeType = prio === "high" ? "badge-danger" : prio === "medium" ? "badge-warn" : "badge-cyan";
          return `
            <div class="improve-item priority-${escapeHtml(prio)}">
              <div class="improve-top">
                <span class="badge ${badgeType}">${escapeHtml(prio.toUpperCase())}</span>
                <span class="badge badge-neutral">${escapeHtml(item.category || "General")}</span>
                <span class="improve-title">${escapeHtml(item.title)}</span>
              </div>
              <p class="improve-issue"><strong>Issue:</strong> ${escapeHtml(item.issue)}</p>
              <p class="improve-rec"><strong>Fix:</strong> ${escapeHtml(item.recommendation)}</p>
            </div>
          `;
        })
        .join("")
    : `<p class="muted">No critical issues detected — your resume structure and metrics look strong!</p>`;

  // Bullet rewrites
  const rewrites = data.bullet_rewrites || [];
  const rewritesEl = document.getElementById("rewritesList");
  rewritesEl.innerHTML = rewrites.length
    ? rewrites
        .map(
          (rw, idx) => `
            <div class="rewrite-card">
              <div class="rewrite-before"><strong>Before:</strong> ${escapeHtml(rw.original)}</div>
              <div class="rewrite-after-row">
                <div><strong>After:</strong> <span id="rwAfter-${idx}">${escapeHtml(rw.improved)}</span></div>
                <button class="copy-mini" type="button" data-copy-idx="${idx}">Copy</button>
              </div>
              <p class="rewrite-reason">${escapeHtml(rw.reason)}</p>
            </div>
          `
        )
        .join("")
    : `<p class="muted">No weak bullet lines flagged.</p>`;

  rewritesEl.querySelectorAll(".copy-mini").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = btn.dataset.copyIdx;
      const text = document.getElementById(`rwAfter-${idx}`)?.textContent || "";
      if (!text) return;
      await navigator.clipboard.writeText(text);
      btn.textContent = "Copied ✓";
      showToast("Rewritten bullet copied to clipboard");
      setTimeout(() => {
        btn.textContent = "Copy";
      }, 1500);
    });
  });

  // Missing keywords
  const missingKw = data.missing_keywords || [];
  document.getElementById("missingKeywordsList").innerHTML = missingKw.length
    ? missingKw.map((kw) => `<span class="chip chip-gap">+ ${escapeHtml(kw)}</span>`).join("")
    : `<span class="muted">Your resume already covers the key terms for your top roles.</span>`;

  // Jobs
  renderJobsList(jobs);

  // Career Roadmap
  const roadmap = data.career_roadmap || [];
  document.getElementById("roadmapList").innerHTML = roadmap
    .map(
      (step) => `
        <div class="roadmap-step">
          <div class="roadmap-top">
            <span class="roadmap-num">${escapeHtml(step.step)}</span>
            <span class="badge badge-success">${escapeHtml(step.impact)}</span>
          </div>
          <h4>${escapeHtml(step.title)}</h4>
          <p>${escapeHtml(step.detail)}</p>
        </div>
      `
    )
    .join("");

  // Dimensions
  const dims = data.dimension_scores || {};
  const dimLabels = [
    ["contact_and_links", "Contact Info & Profile Links"],
    ["structure_and_sections", "ATS Structure & Sections"],
    ["impact_and_metrics", "Quantified Impact & Metrics"],
    ["action_verbs_and_clarity", "Action Verbs & Clarity"],
    ["skills_and_keywords", "Skills & Keyword Depth"],
  ];
  const dimContainer = document.getElementById("dimensionsList");
  dimContainer.innerHTML = dimLabels
    .map(([key, label]) => {
      const val = Math.max(0, Math.min(100, Number(dims[key] || 0)));
      return `
        <div>
          <div class="dim-row-head">
            <span>${escapeHtml(label)}</span>
            <span>${val}/100</span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" data-width="${val}" style="width:0%"></div>
          </div>
        </div>
      `;
    })
    .join("");

  requestAnimationFrame(() => {
    dimContainer.querySelectorAll(".bar-fill").forEach((bar) => {
      bar.style.width = `${bar.dataset.width || 0}%`;
    });
  });

  // Detected Skills
  document.getElementById("skillsCount").textContent = String(skills.length);
  document.getElementById("detectedSkillsList").innerHTML = skills.length
    ? skills.map((s) => `<span class="chip chip-skill">${escapeHtml(s)}</span>`).join("")
    : `<span class="muted">No standard technical/domain keywords detected yet.</span>`;

  // Section Checklist
  const checklist = data.section_checklist || [];
  document.getElementById("sectionChecklist").innerHTML = checklist
    .map((sec) => {
      const st = sec.status || "warn";
      const badgeCls = st === "good" ? "badge-success" : st === "missing" ? "badge-danger" : "badge-warn";
      const label = st === "good" ? "Present" : st === "missing" ? "Missing" : "Optional";
      return `
        <div class="check-item">
          <div class="check-head">
            <span>${escapeHtml(sec.section)}</span>
            <span class="badge ${badgeCls}">${label}</span>
          </div>
          <p class="check-note">${escapeHtml(sec.note)}</p>
        </div>
      `;
    })
    .join("");

  emptyState.classList.add("hidden");
  loadingState.classList.add("hidden");
  resultsDashboard.classList.remove("hidden");

  if (window.innerWidth <= 980 && resultsSection) {
    resultsSection.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

analyzeForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  showError("");

  const formData = new FormData();
  const file = resumeFileInput.files[0];

  if (activeInputMode === "upload") {
    if (!file && !resumeTextInput.value.trim()) {
      showError("Please select a PDF/DOCX/TXT file or switch to 'Paste Text'.");
      return;
    }
    if (file) {
      formData.append("file", file);
    } else {
      formData.append("resume_text", resumeTextInput.value);
    }
  } else {
    if (!resumeTextInput.value.trim()) {
      showError("Please paste your resume text before analyzing.");
      return;
    }
    formData.append("resume_text", resumeTextInput.value);
  }

  formData.append("target_role", targetRoleInput.value);
  formData.append("job_description", jobDescriptionInput.value);
  formData.append("provider", providerSelect.value);
  formData.append("api_key", apiKeyInput.value);

  analyzeBtn.disabled = true;
  emptyState.classList.add("hidden");
  resultsDashboard.classList.add("hidden");
  loadingState.classList.remove("hidden");

  try {
    const resp = await fetch("/api/analyze", {
      method: "POST",
      body: formData,
    });
    const payload = await resp.json();
    if (!resp.ok) {
      throw new Error(payload.detail || "Failed to analyze resume.");
    }
    renderResults(payload);
    showToast("Deep AI resume check complete");
  } catch (err) {
    loadingState.classList.add("hidden");
    emptyState.classList.remove("hidden");
    showError(err.message || "Unexpected error analyzing resume.");
  } finally {
    analyzeBtn.disabled = false;
  }
});

// Interactive AI Career Coach
async function askCoach(questionText) {
  const resumeSource = lastExtractedText || resumeTextInput.value.trim();
  if (!resumeSource) {
    showToast("Analyze a resume first so the coach can read it");
    return;
  }
  const q = questionText.trim();
  if (!q) return;

  coachSendBtn.disabled = true;
  coachSendBtn.textContent = "Thinking...";

  try {
    const resp = await fetch("/api/coach", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        resume_text: resumeSource,
        question: q,
        target_role: targetRoleInput.value,
        provider: providerSelect.value,
        api_key: apiKeyInput.value,
      }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.detail || "Could not get coach response.");
    }

    const placeholder = coachResponses.querySelector(".coach-placeholder");
    if (placeholder) placeholder.remove();

    const entry = document.createElement("div");
    entry.className = "coach-entry";
    entry.innerHTML = `
      <div class="coach-q">Q: ${escapeHtml(q)}</div>
      <div class="coach-a">${escapeHtml(data.answer)}</div>
    `;
    coachResponses.prepend(entry);
    coachQuestionInput.value = "";
  } catch (err) {
    showToast(err.message || "Coach request failed");
  } finally {
    coachSendBtn.disabled = false;
    coachSendBtn.textContent = "Ask Coach";
  }
}

coachForm.addEventListener("submit", (e) => {
  e.preventDefault();
  askCoach(coachQuestionInput.value);
});

document.querySelectorAll(".coach-quick").forEach((btn) => {
  btn.addEventListener("click", () => {
    const q = btn.dataset.q || "";
    coachQuestionInput.value = q;
    askCoach(q);
  });
});

// Sample Resume Loader
btnSample.addEventListener("click", async () => {
  showError("");
  try {
    const resp = await fetch("/api/sample-resume");
    const data = await resp.json();
    setInputMode("paste");
    updateFileSelection(null);
    resumeTextInput.value = data.resume_text || "";
    targetRoleInput.value = data.target_role || "";
    analyzeForm.dispatchEvent(new Event("submit"));
  } catch (err) {
    showError("Could not load sample resume.");
  }
});

// Prompt Modal
async function openPromptModal() {
  if (!cachedPrompts) {
    const resp = await fetch("/api/prompts");
    cachedPrompts = await resp.json();
  }
  systemPromptPre.textContent = cachedPrompts.system_prompt;
  userPromptPre.textContent = cachedPrompts.user_prompt_template;
  promptModal.classList.remove("hidden");
}

btnViewPrompt.addEventListener("click", openPromptModal);
closePromptModal.addEventListener("click", () => promptModal.classList.add("hidden"));
promptModal.querySelector(".modal-backdrop").addEventListener("click", () => promptModal.classList.add("hidden"));

copyPromptBtn.addEventListener("click", async () => {
  if (!cachedPrompts) return;
  const fullText = `SYSTEM PROMPT:\n${cachedPrompts.system_prompt}\n\nUSER PROMPT TEMPLATE:\n${cachedPrompts.user_prompt_template}`;
  await navigator.clipboard.writeText(fullText);
  copyPromptBtn.textContent = "Copied!";
  showToast("Full AI prompt copied to clipboard");
  setTimeout(() => {
    copyPromptBtn.textContent = "Copy Full Prompt";
  }, 1500);
});

// Export / Print
btnDownloadJson.addEventListener("click", () => {
  if (!lastAnalysisResult) return;
  const blob = new Blob([JSON.stringify(lastAnalysisResult, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "resume-analysis-report.json";
  a.click();
  URL.revokeObjectURL(url);
  showToast("Downloaded resume-analysis-report.json");
});

btnPrintReport.addEventListener("click", () => window.print());
