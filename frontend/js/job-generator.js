/* AI Job Description Generator & Platform Recommender Controller */

(function () {
  const { apiFetch, escapeHtml, showToast } = window.HireGenius;

  let currentJobId = null;
  let lastPayload = null;

  function setError(message) {
    const banner = document.getElementById("jobErrorBanner");
    const text = document.getElementById("jobErrorText");
    if (!message) {
      banner.style.display = "none";
      text.textContent = "";
      return;
    }
    banner.style.display = "flex";
    text.textContent = message;
  }

  function setLoading(active, titleText = "Generating Job Description...") {
    const loader = document.getElementById("jobLoader");
    const loaderTitle = document.getElementById("jobLoaderTitle");
    loaderTitle.textContent = titleText;
    if (active) {
      loader.classList.add("active");
    } else {
      loader.classList.remove("active");
    }
  }

  function collectFormPayload() {
    const skillsRaw = document.getElementById("jgSkills").value;
    const required_skills = skillsRaw
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

    if (!required_skills.length) {
      throw new Error("Please enter at least one required skill.");
    }

    return {
      job_title: document.getElementById("jgTitle").value.trim(),
      company_name: document.getElementById("jgCompany").value.trim(),
      required_skills,
      experience_level: document.getElementById("jgExperience").value,
      salary_range: document.getElementById("jgSalary").value.trim() || "Competitive / Based on experience",
      location: document.getElementById("jgLocation").value.trim(),
      job_type: document.getElementById("jgType").value,
    };
  }

  async function runJobGeneration(payload) {
    setError("");
    const generateBtn = document.getElementById("generateJdBtn");
    const regenerateBtn = document.getElementById("regenerateJdBtn");
    generateBtn.disabled = true;
    regenerateBtn.disabled = true;
    setLoading(true, "Generating Job Description with Gemini...");

    try {
      const result = await apiFetch("/api/jobs/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      lastPayload = payload;
      currentJobId = result.job_description_id;

      document.getElementById("generatedTitleInput").value = result.professional_job_title;
      document.getElementById("generatedJdTextarea").value = result.full_text;
      document.getElementById("jdSavedBadge").textContent =
        `Saved in SQLite (Job #${result.job_description_id}) • Model: ${result.model_used}`;

      document.getElementById("regenerateJdBtn").disabled = false;
      document.getElementById("saveJdEditsBtn").disabled = false;
      showToast("Job Description generated and saved!", "success");
    } catch (err) {
      setError(err.message);
      showToast(err.message, "error");
    } finally {
      setLoading(false);
      generateBtn.disabled = false;
      regenerateBtn.disabled = !lastPayload;
    }
  }

  async function saveEdits() {
    if (!currentJobId) {
      showToast("Generate a Job Description first to save edits.", "error");
      return;
    }
    const title = document.getElementById("generatedTitleInput").value.trim();
    const full_text = document.getElementById("generatedJdTextarea").value.trim();
    if (!title || full_text.length < 20) {
      showToast("Title and Job Description text cannot be empty.", "error");
      return;
    }

    try {
      await apiFetch(`/api/jobs/${currentJobId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, full_text }),
      });
      document.getElementById("jdSavedBadge").textContent = `Edits saved to SQLite (Job #${currentJobId})`;
      showToast("Job Description edits saved.", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function recommendPlatforms() {
    setError("");
    const jdText = document.getElementById("generatedJdTextarea").value.trim();
    if (jdText.length < 30 && !currentJobId) {
      setError("Please generate or paste a Job Description (minimum 30 characters) first.");
      return;
    }

    const btn = document.getElementById("recommendPlatformsBtn");
    btn.disabled = true;
    setLoading(true, "Analysing Best Recruitment Platforms...");

    try {
      const data = await apiFetch("/api/jobs/recommend-platforms", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_description_id: currentJobId,
          jd_text: jdText,
        }),
      });

      renderPlatformRecommendations(data);
      showToast("Platform recommendations generated.", "success");
    } catch (err) {
      setError(err.message);
      showToast(err.message, "error");
    } finally {
      setLoading(false);
      btn.disabled = false;
    }
  }

  function renderPlatformRecommendations(data) {
    const card = document.getElementById("platformResultsCard");
    const disclaimerText = document.getElementById("platformDisclaimerText");
    const grid = document.getElementById("platformGrid");

    card.style.display = "block";
    disclaimerText.textContent = data.disclaimer;

    const priorityClassMap = {
      High: "badge-shortlisted",
      Medium: "badge-analysed",
      Low: "badge-pending",
    };

    grid.innerHTML = (data.platforms || [])
      .map(
        (p) => `
      <div class="glass-card platform-card" style="padding:18px;">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
          <h4 style="font-size:17px;">${escapeHtml(p.platform_name)}</h4>
          <span class="badge ${priorityClassMap[p.fit_priority] || "badge-pending"}">${escapeHtml(p.fit_priority)} Fit</span>
        </div>

        <div>
          <span class="badge badge-ai" style="margin-bottom:6px;">AI Recommendation</span>
          <p style="font-size:13.5px; color:var(--text-primary);">${escapeHtml(p.why_recommended)}</p>
        </div>

        <div style="font-size:13px; color:var(--text-secondary);">
          <strong style="color:var(--text-primary);">Suitable Candidates:</strong> ${escapeHtml(p.suitable_candidate_type)}
        </div>

        <div class="tag-cloud">
          ${(p.relevant_job_categories || []).map((cat) => `<span class="skill-tag">${escapeHtml(cat)}</span>`).join("")}
        </div>

        <div class="verified-box">
          <div style="font-weight:600; color:var(--accent-cyan); margin-bottom:3px;">Verified Platform Scope</div>
          <div>${escapeHtml(p.verified_platform_features)}</div>
          <div style="margin-top:6px; font-size:11.5px; color:#fbbf24;">
            <i class="fa-solid fa-circle-info"></i> ${escapeHtml(p.published_status)}
          </div>
        </div>
      </div>
    `
      )
      .join("");
  }

  document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("jobGeneratorForm");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const payload = collectFormPayload();
        await runJobGeneration(payload);
      } catch (err) {
        setError(err.message);
        showToast(err.message, "error");
      }
    });

    document.getElementById("regenerateJdBtn").addEventListener("click", async () => {
      if (lastPayload) {
        await runJobGeneration(lastPayload);
      }
    });

    document.getElementById("saveJdEditsBtn").addEventListener("click", saveEdits);

    document.getElementById("copyJdBtn").addEventListener("click", async () => {
      const text = document.getElementById("generatedJdTextarea").value.trim();
      if (!text) {
        showToast("Nothing to copy yet.", "error");
        return;
      }
      try {
        await navigator.clipboard.writeText(text);
        showToast("Job Description copied to clipboard.", "success");
      } catch {
        showToast("Clipboard copy blocked by browser; select text manually.", "error");
      }
    });

    document.getElementById("useForScreeningBtn").addEventListener("click", () => {
      if (currentJobId) {
        window.location.href = `screening.html?job_id=${currentJobId}`;
      } else {
        window.location.href = "screening.html";
      }
    });

    document.getElementById("recommendPlatformsBtn").addEventListener("click", recommendPlatforms);
  });
})();
