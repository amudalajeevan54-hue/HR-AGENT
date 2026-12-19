/* Batch AI Resume Screening Controller */

(function () {
  const { apiFetch, escapeHtml, getStatusBadgeClass, showToast } = window.HireGenius;

  let selectedFiles = [];
  let uploadedBatchId = null;
  let uploadedCandidateIds = [];
  let savedJobsMap = new Map();

  function setError(message) {
    const banner = document.getElementById("screeningErrorBanner");
    const text = document.getElementById("screeningErrorText");
    if (!message) {
      banner.style.display = "none";
      text.textContent = "";
      return;
    }
    banner.style.display = "flex";
    text.textContent = message;
  }

  function renderSelectedFiles() {
    const list = document.getElementById("selectedFileList");
    if (!selectedFiles.length) {
      list.innerHTML = "";
      return;
    }
    list.innerHTML = selectedFiles
      .map(
        (file, idx) => `
      <div class="file-chip">
        <div style="display:flex; align-items:center; gap:8px; min-width:0;">
          <i class="fa-solid ${file.name.toLowerCase().endsWith(".pdf") ? "fa-file-pdf" : "fa-file-word"}" style="color:var(--accent-cyan);"></i>
          <span style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escapeHtml(file.name)}</span>
          <span style="color:var(--text-muted); font-size:11.5px;">(${(file.size / 1024).toFixed(0)} KB)</span>
        </div>
        <button type="button" data-remove-idx="${idx}" title="Remove file"><i class="fa-solid fa-xmark"></i></button>
      </div>
    `
      )
      .join("");

    list.querySelectorAll("button[data-remove-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.getAttribute("data-remove-idx"));
        selectedFiles.splice(idx, 1);
        renderSelectedFiles();
      });
    });
  }

  function addFiles(fileList) {
    setError("");
    const incoming = Array.from(fileList || []);
    for (const file of incoming) {
      const lower = file.name.toLowerCase();
      if (!lower.endsWith(".pdf") && !lower.endsWith(".docx")) {
        showToast(`Skipped "${file.name}": only PDF and DOCX resumes are supported.`, "error");
        continue;
      }
      if (!selectedFiles.some((f) => f.name === file.name && f.size === file.size)) {
        selectedFiles.push(file);
      }
    }
    renderSelectedFiles();
  }

  async function loadSavedJobsAndPendingQueue() {
    const select = document.getElementById("savedJobSelect");
    const pendingNotice = document.getElementById("pendingQueueNotice");

    try {
      const [jobsData, candidatesData] = await Promise.all([
        apiFetch("/api/jobs"),
        apiFetch("/api/candidates?status=Pending%20Analysis"),
      ]);

      savedJobsMap.clear();
      (jobsData.jobs || []).forEach((job) => {
        savedJobsMap.set(String(job.id), job);
        const opt = document.createElement("option");
        opt.value = String(job.id);
        opt.textContent = `${job.title}${job.company_name ? ` — ${job.company_name}` : ""}`;
        select.appendChild(opt);
      });

      const params = new URLSearchParams(window.location.search);
      const jobIdParam = params.get("job_id");
      if (jobIdParam && savedJobsMap.has(jobIdParam)) {
        select.value = jobIdParam;
        document.getElementById("jdTextarea").value = savedJobsMap.get(jobIdParam).full_text;
      }

      if (candidatesData.total > 0) {
        pendingNotice.textContent = `${candidatesData.total} previously uploaded resume(s) are awaiting AI analysis.`;
      }
    } catch {
      // Ignore silent preload failures; health notice handles backend status
    }
  }

  async function uploadSelectedResumes() {
    if (!selectedFiles.length) {
      throw new Error("Please select at least one PDF or DOCX resume to upload.");
    }

    const formData = new FormData();
    const batchName = document.getElementById("batchNameInput").value.trim();
    if (batchName) {
      formData.append("batch_name", batchName);
    }
    for (const file of selectedFiles) {
      formData.append("files", file);
    }

    const data = await apiFetch("/api/resumes/upload", {
      method: "POST",
      body: formData,
    });

    uploadedBatchId = data.batch_id;
    uploadedCandidateIds = (data.candidates || []).map((c) => c.candidate_id);

    const statusBox = document.getElementById("uploadedBatchStatus");
    const statusText = document.getElementById("uploadedBatchText");
    statusBox.style.display = "flex";
    statusText.textContent = `Uploaded ${data.uploaded_count} resume(s) to Batch #${data.batch_id}.`;

    if (data.errors && data.errors.length) {
      showToast(`${data.errors.length} file(s) failed validation: ${data.errors[0].error}`, "error");
    } else {
      showToast(`Uploaded ${data.uploaded_count} resume(s) successfully.`, "success");
    }

    selectedFiles = [];
    renderSelectedFiles();
    return data;
  }

  async function runScreening() {
    setError("");
    const runBtn = document.getElementById("runScreeningBtn");
    const uploadBtn = document.getElementById("uploadOnlyBtn");
    const loader = document.getElementById("screeningLoader");
    const emptyState = document.getElementById("screeningEmptyState");
    const summaryCard = document.getElementById("resultsSummaryCard");
    const resultsList = document.getElementById("screeningResultsList");
    const loaderStage = document.getElementById("loaderStageText");

    const jdText = document.getElementById("jdTextarea").value.trim();
    const jdFile = document.getElementById("jdFileInput").files[0] || null;
    const selectedJobId = document.getElementById("savedJobSelect").value;

    if (!jdText && !jdFile && !selectedJobId) {
      setError("Please paste a Job Description, upload a JD file, or choose a saved Job Description.");
      return;
    }

    runBtn.disabled = true;
    uploadBtn.disabled = true;
    emptyState.style.display = "none";
    summaryCard.style.display = "none";
    resultsList.innerHTML = "";
    loader.classList.add("active");

    try {
      // Upload newly selected files first if user didn't click Upload separately
      if (selectedFiles.length > 0) {
        loaderStage.textContent = `Validating and extracting text from ${selectedFiles.length} resume(s)...`;
        await uploadSelectedResumes();
      }

      loaderStage.textContent = "Running Gemini AI analysis, PII-masked matching, and interview question generation...";

      const formData = new FormData();
      if (jdText) formData.append("jd_text", jdText);
      if (selectedJobId) formData.append("job_description_id", selectedJobId);
      if (jdFile) formData.append("jd_file", jdFile);
      if (uploadedBatchId) formData.append("batch_id", String(uploadedBatchId));
      if (uploadedCandidateIds.length) {
        formData.append("candidate_ids", JSON.stringify(uploadedCandidateIds));
      }

      const result = await apiFetch("/api/screening/analyze", {
        method: "POST",
        body: formData,
      });

      renderScreeningResults(result);
      showToast(`Screening complete: ${result.analysed_count} candidate(s) ranked.`, "success");
    } catch (err) {
      setError(err.message);
      showToast(err.message, "error");
      if (!resultsList.innerHTML) {
        emptyState.style.display = "block";
      }
    } finally {
      loader.classList.remove("active");
      runBtn.disabled = false;
      uploadBtn.disabled = false;
    }
  }

  function renderScreeningResults(data) {
    const summaryCard = document.getElementById("resultsSummaryCard");
    const roleTitle = document.getElementById("resultsRoleTitle");
    const metaText = document.getElementById("resultsMetaText");
    const avgBadge = document.getElementById("resultsAvgBadge");
    const resultsList = document.getElementById("screeningResultsList");

    summaryCard.style.display = "block";
    roleTitle.innerHTML = `<i class="fa-solid fa-trophy"></i> Ranked Candidates — ${escapeHtml(data.job_title)}`;
    metaText.textContent = `${data.analysed_count} candidate(s) evaluated via ${data.model_used} • ${data.scoring_notice}`;
    avgBadge.textContent = `Avg Score: ${data.average_score}%`;

    const candidates = data.candidates || [];
    if (!candidates.length) {
      document.getElementById("screeningEmptyState").style.display = "block";
      return;
    }

    resultsList.innerHTML = candidates
      .map((c) => {
        const b = c.score_breakdown || {};
        return `
        <article class="glass-card result-card" data-candidate-id="${c.candidate_id}">
          <div class="result-header">
            <div>
              <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
                <span class="badge badge-ai">#${c.rank}</span>
                <span class="badge badge-pending">${escapeHtml(c.candidate_code)}</span>
                <h3 style="font-size:19px;">${escapeHtml(c.name)}</h3>
                <span class="badge ${getStatusBadgeClass(c.status)}" id="statusBadge-${c.candidate_id}">${escapeHtml(c.status)}</span>
              </div>
              <div style="font-size:12.5px; color:var(--text-secondary); margin-top:6px;">
                File: ${escapeHtml(c.original_filename)} • Experience: ${c.experience_years || 0} yrs
              </div>
              ${
                c.needs_manual_review
                  ? `<div style="margin-top:8px; font-size:12.5px; color:#fbbf24;"><i class="fa-solid fa-triangle-exclamation"></i> Manual Review Flag: ${escapeHtml(c.review_reason || "Recommended for recruiter verification")}</div>`
                  : ""
              }
            </div>
            <div class="score-pill">
              <div class="score-number">${c.matching_score}%</div>
              <span style="font-size:11.5px; color:var(--text-muted);">Job Criteria Match</span>
            </div>
          </div>

          <div class="breakdown-grid">
            ${renderBreakdownBar("Skills Match (45%)", b.skills_match)}
            ${renderBreakdownBar("Experience (25%)", b.experience_match)}
            ${renderBreakdownBar("Projects (15%)", b.project_relevance)}
            ${renderBreakdownBar("Education & Certs (15%)", b.education_cert_match)}
          </div>

          <div style="margin-bottom:14px;">
            <div class="form-label" style="margin-bottom:6px;">Relevant Skills</div>
            <div class="tag-cloud">
              ${(c.relevant_skills || []).map((s) => `<span class="skill-tag">${escapeHtml(s)}</span>`).join("") || '<span style="color:var(--text-muted); font-size:13px;">None extracted</span>'}
            </div>
          </div>

          <div class="two-col-lists">
            <div>
              <div class="form-label" style="margin-bottom:6px;">Matched Requirements</div>
              <div class="tag-cloud">
                ${(c.matched_requirements || []).map((m) => `<span class="skill-tag matched">${escapeHtml(m)}</span>`).join("") || '<span style="color:var(--text-muted); font-size:13px;">No direct matches noted</span>'}
              </div>
            </div>
            <div>
              <div class="form-label" style="margin-bottom:6px;">Missing Requirements</div>
              <div class="tag-cloud">
                ${(c.missing_requirements || []).map((m) => `<span class="skill-tag missing">${escapeHtml(m)}</span>`).join("") || '<span style="color:var(--text-muted); font-size:13px;">No major gaps identified</span>'}
              </div>
            </div>
          </div>

          <div class="two-col-lists">
            <div>
              <div class="form-label" style="margin-bottom:6px;">Strengths</div>
              <ul class="detail-list">
                ${(c.strengths || []).map((s) => `<li><i class="fa-solid fa-check" style="color:var(--success); margin-top:4px;"></i><span>${escapeHtml(s)}</span></li>`).join("")}
              </ul>
            </div>
            <div>
              <div class="form-label" style="margin-bottom:6px;">Areas Requiring Further Evaluation</div>
              <ul class="detail-list">
                ${(c.areas_for_evaluation || []).map((a) => `<li><i class="fa-solid fa-circle-question" style="color:var(--warning); margin-top:4px;"></i><span>${escapeHtml(a)}</span></li>`).join("")}
              </ul>
            </div>
          </div>

          <div class="two-col-lists" style="margin-top:14px;">
            <div>
              <div class="form-label" style="margin-bottom:6px;">Education</div>
              <ul class="detail-list">
                ${(c.education || []).map((e) => `<li><i class="fa-solid fa-graduation-cap" style="color:var(--accent-cyan); margin-top:4px;"></i><span>${escapeHtml(e)}</span></li>`).join("") || '<li style="color:var(--text-muted);">Not listed</li>'}
              </ul>
            </div>
            <div>
              <div class="form-label" style="margin-bottom:6px;">Experience Summary</div>
              <ul class="detail-list">
                ${(c.experience || []).slice(0, 4).map((e) => `<li><i class="fa-solid fa-briefcase" style="color:var(--accent-purple); margin-top:4px;"></i><span>${escapeHtml(e)}</span></li>`).join("") || '<li style="color:var(--text-muted);">Not listed</li>'}
              </ul>
            </div>
          </div>

          <div style="margin-top:16px; padding:13px 15px; border-radius:10px; background:rgba(9,14,30,0.68); border:1px solid var(--border-subtle);">
            <div class="form-label" style="margin-bottom:4px;"><i class="fa-solid fa-robot" style="color:var(--accent-cyan);"></i> AI Explainability Summary</div>
            <p style="font-size:13.5px; color:var(--text-primary);">${escapeHtml(c.ai_explanation)}</p>
          </div>

          <div style="margin-top:14px;">
            <div class="form-label" style="margin-bottom:6px;"><i class="fa-solid fa-comments" style="color:var(--accent-purple);"></i> Suggested Personalised Interview Questions</div>
            <ol style="padding-left:18px; display:flex; flex-direction:column; gap:5px; font-size:13.5px; color:var(--text-secondary);">
              ${(c.interview_questions || []).map((q) => `<li>${escapeHtml(q)}</li>`).join("")}
            </ol>
          </div>

          <div style="display:flex; gap:10px; flex-wrap:wrap; margin-top:18px; padding-top:14px; border-top:1px solid var(--border-subtle);">
            <button type="button" class="btn btn-success btn-sm" onclick="window.screeningQuickStatus(${c.candidate_id}, 'Shortlisted')">
              <i class="fa-solid fa-check"></i> Shortlist
            </button>
            <button type="button" class="btn btn-warning btn-sm" onclick="window.screeningQuickStatus(${c.candidate_id}, 'Manual Review')">
              <i class="fa-solid fa-eye"></i> Mark Manual Review
            </button>
            <button type="button" class="btn btn-danger btn-sm" onclick="window.screeningQuickStatus(${c.candidate_id}, 'Rejected')">
              <i class="fa-solid fa-ban"></i> Reject
            </button>
          </div>
        </article>
      `;
      })
      .join("");
  }

  function renderBreakdownBar(label, value) {
    const score = Math.round(Number(value) || 0);
    return `
      <div class="breakdown-item">
        <div class="breakdown-top">
          <span>${escapeHtml(label)}</span>
          <strong>${score}%</strong>
        </div>
        <div class="progress-track">
          <div class="progress-fill" style="width:${Math.max(0, Math.min(100, score))}%;"></div>
        </div>
      </div>
    `;
  }

  window.screeningQuickStatus = async function (candidateId, status) {
    try {
      const updated = await apiFetch(`/api/candidates/${candidateId}/status`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      const badge = document.getElementById(`statusBadge-${candidateId}`);
      if (badge) {
        badge.className = `badge ${getStatusBadgeClass(updated.status)}`;
        badge.textContent = updated.status;
      }
      showToast(`Candidate ${updated.candidate_code} marked as ${updated.status}.`, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  document.addEventListener("DOMContentLoaded", () => {
    const dropzone = document.getElementById("resumeDropzone");
    const fileInput = document.getElementById("resumeFileInput");
    const uploadOnlyBtn = document.getElementById("uploadOnlyBtn");
    const clearFilesBtn = document.getElementById("clearFilesBtn");
    const runBtn = document.getElementById("runScreeningBtn");
    const savedJobSelect = document.getElementById("savedJobSelect");

    dropzone.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", (e) => {
      addFiles(e.target.files);
      fileInput.value = "";
    });

    dropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      addFiles(e.dataTransfer.files);
    });

    clearFilesBtn.addEventListener("click", () => {
      selectedFiles = [];
      renderSelectedFiles();
    });

    uploadOnlyBtn.addEventListener("click", async () => {
      setError("");
      uploadOnlyBtn.disabled = true;
      try {
        await uploadSelectedResumes();
      } catch (err) {
        setError(err.message);
        showToast(err.message, "error");
      } finally {
        uploadOnlyBtn.disabled = false;
      }
    });

    savedJobSelect.addEventListener("change", () => {
      const job = savedJobsMap.get(savedJobSelect.value);
      if (job) {
        document.getElementById("jdTextarea").value = job.full_text;
      }
    });

    runBtn.addEventListener("click", runScreening);
    loadSavedJobsAndPendingQueue();
  });
})();
