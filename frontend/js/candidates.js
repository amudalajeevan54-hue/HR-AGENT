/* Candidate Management Controller */

(function () {
  const { apiFetch, escapeHtml, getStatusBadgeClass, formatDate, showToast } = window.HireGenius;

  let activeCandidateId = null;

  function buildQueryParams() {
    const params = new URLSearchParams();
    const search = document.getElementById("candidateSearchInput").value.trim();
    const status = document.getElementById("statusFilterSelect").value;
    const scoreFilter = document.getElementById("scoreFilterSelect").value;
    const sortBy = document.getElementById("sortSelect").value;

    if (search) params.set("search", search);
    if (status && status !== "All") params.set("status", status);
    if (scoreFilter === "under50") {
      params.set("max_score", "49.9");
    } else if (scoreFilter) {
      params.set("min_score", scoreFilter);
    }
    if (sortBy) params.set("sort_by", sortBy);

    return params.toString();
  }

  async function loadCandidates() {
    const tbody = document.getElementById("candidatesTableBody");
    const emptyState = document.getElementById("candidatesEmptyState");
    const tableWrap = document.getElementById("candidatesTableWrap");

    try {
      const qs = buildQueryParams();
      const data = await apiFetch(`/api/candidates${qs ? `?${qs}` : ""}`);
      const list = data.candidates || [];

      if (!list.length) {
        tableWrap.style.display = "none";
        emptyState.style.display = "block";
        tbody.innerHTML = "";
        return;
      }

      tableWrap.style.display = "block";
      emptyState.style.display = "none";

      tbody.innerHTML = list
        .map((c) => {
          const topSkills = (c.relevant_skills && c.relevant_skills.length ? c.relevant_skills : c.skills || []).slice(0, 4);
          const scoreBadge =
            c.matching_score !== null && c.matching_score !== undefined
              ? `<strong style="font-size:15px; color:var(--accent-cyan);">${c.matching_score}%</strong>`
              : `<span style="color:var(--text-muted); font-size:12.5px;">Not analysed</span>`;

          return `
          <tr>
            <td><span class="badge badge-pending">${escapeHtml(c.candidate_code)}</span></td>
            <td>
              <div style="font-weight:600;">${escapeHtml(c.name)}</div>
              <div style="font-size:11.5px; color:var(--text-muted);">${escapeHtml(c.original_filename)}</div>
            </td>
            <td>${escapeHtml(c.job_title || "—")}</td>
            <td>
              <div class="tag-cloud">
                ${topSkills.map((s) => `<span class="skill-tag">${escapeHtml(s)}</span>`).join("") || '<span style="color:var(--text-muted);">—</span>'}
              </div>
            </td>
            <td>${c.experience_years ? `${c.experience_years} yrs` : "—"}</td>
            <td>${scoreBadge}</td>
            <td><span class="badge ${getStatusBadgeClass(c.status)}">${escapeHtml(c.status)}</span></td>
            <td>
              <div style="display:flex; gap:6px; flex-wrap:wrap;">
                <button type="button" class="btn btn-secondary btn-sm" onclick="window.openCandidateModal(${c.candidate_id})" title="View Details">
                  <i class="fa-solid fa-eye"></i> View
                </button>
                <button type="button" class="btn btn-success btn-sm" onclick="window.updateCandidateStatus(${c.candidate_id}, 'Shortlisted')" title="Shortlist">
                  <i class="fa-solid fa-check"></i>
                </button>
                <button type="button" class="btn btn-warning btn-sm" onclick="window.updateCandidateStatus(${c.candidate_id}, 'Manual Review')" title="Mark Manual Review">
                  <i class="fa-solid fa-flag"></i>
                </button>
                <button type="button" class="btn btn-danger btn-sm" onclick="window.updateCandidateStatus(${c.candidate_id}, 'Rejected')" title="Reject">
                  <i class="fa-solid fa-xmark"></i>
                </button>
                <button type="button" class="btn btn-danger btn-sm" onclick="window.deleteCandidateRecord(${c.candidate_id}, '${escapeHtml(c.name)}')" title="Delete Candidate">
                  <i class="fa-solid fa-trash"></i>
                </button>
              </div>
            </td>
          </tr>
        `;
        })
        .join("");
    } catch (err) {
      showToast(`Failed to load candidates: ${err.message}`, "error");
    }
  }

  window.updateCandidateStatus = async function (candidateId, status) {
    try {
      const updated = await apiFetch(`/api/candidates/${candidateId}/status`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      showToast(`${updated.name} (${updated.candidate_code}) updated to ${updated.status}.`, "success");
      await loadCandidates();
      if (activeCandidateId === candidateId) {
        await window.openCandidateModal(candidateId);
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  window.deleteCandidateRecord = async function (candidateId, name) {
    if (!window.confirm(`Permanently delete candidate "${name}" and remove their uploaded resume file?`)) {
      return;
    }
    try {
      await apiFetch(`/api/candidates/${candidateId}`, { method: "DELETE" });
      showToast(`Candidate "${name}" deleted permanently.`, "info");
      if (activeCandidateId === candidateId) {
        closeModal();
      }
      await loadCandidates();
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  window.openCandidateModal = async function (candidateId) {
    const modal = document.getElementById("candidateModal");
    const body = document.getElementById("modalBodyContent");
    activeCandidateId = candidateId;

    try {
      const c = await apiFetch(`/api/candidates/${candidateId}`);
      document.getElementById("modalCandidateCode").textContent = c.candidate_code;
      document.getElementById("modalCandidateName").textContent = c.name;
      document.getElementById("modalCandidateMeta").textContent =
        `File: ${c.original_filename} • Experience: ${c.experience_years || 0} yrs • Current Status: ${c.status}`;

      const b = c.score_breakdown || {};
      const hasScore = c.matching_score !== null && c.matching_score !== undefined;

      body.innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:16px; padding:14px; border-radius:12px; background:rgba(15,23,46,0.85); border:1px solid var(--border-subtle);">
          <div>
            <div style="font-size:12px; color:var(--text-muted);">Target Role</div>
            <div style="font-weight:600; font-size:15px;">${escapeHtml(c.job_title || "Not screened against a JD yet")}</div>
            ${c.needs_manual_review ? `<div style="font-size:12.5px; color:#fbbf24; margin-top:4px;"><i class="fa-solid fa-triangle-exclamation"></i> ${escapeHtml(c.review_reason)}</div>` : ""}
          </div>
          <div style="text-align:right;">
            <div class="score-number">${hasScore ? `${c.matching_score}%` : "N/A"}</div>
            <span class="badge ${getStatusBadgeClass(c.status)}">${escapeHtml(c.status)}</span>
          </div>
        </div>

        ${
          hasScore
            ? `
          <div class="breakdown-grid" style="margin-bottom:16px;">
            ${miniBar("Skills Match", b.skills_match)}
            ${miniBar("Experience", b.experience_match)}
            ${miniBar("Projects", b.project_relevance)}
            ${miniBar("Education & Certs", b.education_cert_match)}
          </div>
        `
            : ""
        }

        <div style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:18px;">
          <button type="button" class="btn btn-success btn-sm" onclick="window.updateCandidateStatus(${c.candidate_id}, 'Shortlisted')"><i class="fa-solid fa-check"></i> Shortlist</button>
          <button type="button" class="btn btn-warning btn-sm" onclick="window.updateCandidateStatus(${c.candidate_id}, 'Manual Review')"><i class="fa-solid fa-flag"></i> Manual Review</button>
          <button type="button" class="btn btn-danger btn-sm" onclick="window.updateCandidateStatus(${c.candidate_id}, 'Rejected')"><i class="fa-solid fa-ban"></i> Reject</button>
          <button type="button" class="btn btn-danger btn-sm" onclick="window.deleteCandidateRecord(${c.candidate_id}, '${escapeHtml(c.name)}')"><i class="fa-solid fa-trash"></i> Delete Permanently</button>
        </div>

        <div class="form-group">
          <div class="form-label">Extracted Skills</div>
          <div class="tag-cloud">
            ${(c.skills || []).map((s) => `<span class="skill-tag">${escapeHtml(s)}</span>`).join("") || '<span style="color:var(--text-muted);">None</span>'}
          </div>
        </div>

        ${
          hasScore
            ? `
          <div class="two-col-lists" style="margin-bottom:16px;">
            <div>
              <div class="form-label" style="margin-bottom:6px;">Matched Requirements</div>
              <div class="tag-cloud">${(c.matched_requirements || []).map((m) => `<span class="skill-tag matched">${escapeHtml(m)}</span>`).join("") || '<span style="color:var(--text-muted);">None</span>'}</div>
            </div>
            <div>
              <div class="form-label" style="margin-bottom:6px;">Missing Requirements</div>
              <div class="tag-cloud">${(c.missing_requirements || []).map((m) => `<span class="skill-tag missing">${escapeHtml(m)}</span>`).join("") || '<span style="color:var(--text-muted);">None</span>'}</div>
            </div>
          </div>

          <div class="two-col-lists" style="margin-bottom:16px;">
            <div>
              <div class="form-label" style="margin-bottom:6px;">Strengths</div>
              <ul class="detail-list">${(c.strengths || []).map((s) => `<li><i class="fa-solid fa-check" style="color:var(--success); margin-top:4px;"></i><span>${escapeHtml(s)}</span></li>`).join("")}</ul>
            </div>
            <div>
              <div class="form-label" style="margin-bottom:6px;">Areas Requiring Evaluation</div>
              <ul class="detail-list">${(c.areas_for_evaluation || []).map((a) => `<li><i class="fa-solid fa-circle-question" style="color:var(--warning); margin-top:4px;"></i><span>${escapeHtml(a)}</span></li>`).join("")}</ul>
            </div>
          </div>

          <div style="margin-bottom:16px; padding:12px 14px; border-radius:10px; background:rgba(9,14,30,0.72); border:1px solid var(--border-subtle);">
            <div class="form-label" style="margin-bottom:4px;">AI Explanation</div>
            <p style="font-size:13.5px;">${escapeHtml(c.ai_explanation)}</p>
          </div>

          <div style="margin-bottom:18px;">
            <div class="form-label" style="margin-bottom:6px;">Suggested Interview Questions</div>
            <ol style="padding-left:18px; font-size:13.5px; color:var(--text-secondary); display:flex; flex-direction:column; gap:4px;">
              ${(c.interview_questions || []).map((q) => `<li>${escapeHtml(q)}</li>`).join("")}
            </ol>
          </div>
        `
            : ""
        }

        <div class="two-col-lists" style="margin-bottom:18px;">
          <div>
            <div class="form-label" style="margin-bottom:6px;">Education &amp; Certifications</div>
            <ul class="detail-list">
              ${(c.education || []).map((e) => `<li><i class="fa-solid fa-graduation-cap" style="color:var(--accent-cyan);"></i><span>${escapeHtml(e)}</span></li>`).join("")}
              ${(c.certifications || []).map((cert) => `<li><i class="fa-solid fa-certificate" style="color:var(--accent-purple);"></i><span>${escapeHtml(cert)}</span></li>`).join("")}
            </ul>
          </div>
          <div>
            <div class="form-label" style="margin-bottom:6px;">Experience &amp; Projects</div>
            <ul class="detail-list">
              ${(c.experience || []).slice(0, 4).map((e) => `<li><i class="fa-solid fa-briefcase" style="color:var(--accent-blue);"></i><span>${escapeHtml(e)}</span></li>`).join("")}
              ${(c.projects || []).slice(0, 3).map((p) => `<li><i class="fa-solid fa-code" style="color:var(--success);"></i><span>${escapeHtml(p)}</span></li>`).join("")}
            </ul>
          </div>
        </div>

        <hr style="border:none; border-top:1px solid var(--border-subtle); margin:16px 0;" />

        <div>
          <div class="form-label" style="margin-bottom:8px;"><i class="fa-solid fa-note-sticky"></i> Recruiter Notes</div>
          <div style="display:flex; gap:10px; margin-bottom:14px;">
            <input type="text" id="newRecruiterNoteInput" class="form-control" placeholder="Add interview feedback, compensation fit, or follow-up note..." />
            <button type="button" class="btn btn-primary" id="saveNoteBtn">Add Note</button>
          </div>
          <div id="candidateNotesList" style="display:flex; flex-direction:column; gap:8px;">
            ${
              (c.notes || []).length
                ? c.notes
                    .map(
                      (n) => `
                  <div style="padding:10px 12px; border-radius:8px; background:rgba(15,23,46,0.8); border:1px solid var(--border-subtle);">
                    <div style="font-size:13.5px;">${escapeHtml(n.note)}</div>
                    <div style="font-size:11.5px; color:var(--text-muted); margin-top:4px;">${escapeHtml(n.author)} • ${formatDate(n.created_at)}</div>
                  </div>
                `
                    )
                    .join("")
                : '<div style="font-size:13px; color:var(--text-muted);">No recruiter notes added yet.</div>'
            }
          </div>
        </div>
      `;

      document.getElementById("saveNoteBtn").addEventListener("click", async () => {
        const input = document.getElementById("newRecruiterNoteInput");
        const noteText = input.value.trim();
        if (!noteText) {
          showToast("Please enter a note before saving.", "error");
          return;
        }
        try {
          await apiFetch(`/api/candidates/${candidateId}/notes`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ note: noteText, author: "Recruiter" }),
          });
          showToast("Recruiter note saved.", "success");
          await window.openCandidateModal(candidateId);
          await loadCandidates();
        } catch (err) {
          showToast(err.message, "error");
        }
      });

      modal.classList.add("open");
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  function miniBar(label, value) {
    const score = Math.round(Number(value) || 0);
    return `
      <div class="breakdown-item">
        <div class="breakdown-top"><span>${escapeHtml(label)}</span><strong>${score}%</strong></div>
        <div class="progress-track"><div class="progress-fill" style="width:${Math.max(0, Math.min(100, score))}%;"></div></div>
      </div>
    `;
  }

  function closeModal() {
    document.getElementById("candidateModal").classList.remove("open");
    activeCandidateId = null;
  }

  document.addEventListener("DOMContentLoaded", () => {
    const params = new URLSearchParams(window.location.search);
    const initialStatus = params.get("status");
    if (initialStatus) {
      document.getElementById("statusFilterSelect").value = initialStatus;
    }

    const searchInput = document.getElementById("candidateSearchInput");
    const statusSelect = document.getElementById("statusFilterSelect");
    const scoreSelect = document.getElementById("scoreFilterSelect");
    const sortSelect = document.getElementById("sortSelect");
    const resetBtn = document.getElementById("resetFiltersBtn");

    let searchTimer = null;
    searchInput.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadCandidates, 250);
    });
    statusSelect.addEventListener("change", loadCandidates);
    scoreSelect.addEventListener("change", loadCandidates);
    sortSelect.addEventListener("change", loadCandidates);

    resetBtn.addEventListener("click", () => {
      searchInput.value = "";
      statusSelect.value = "All";
      scoreSelect.value = "";
      sortSelect.value = "score_desc";
      loadCandidates();
    });

    document.getElementById("closeModalBtn").addEventListener("click", closeModal);
    document.getElementById("candidateModal").addEventListener("click", (e) => {
      if (e.target.id === "candidateModal") closeModal();
    });

    loadCandidates();
  });
})();
