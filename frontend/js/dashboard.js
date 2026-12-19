/* Recruiter Dashboard Controller */

(function () {
  const { apiFetch, animateValue, escapeHtml, getStatusBadgeClass, formatDate, showToast } =
    window.HireGenius;

  let rankingChart = null;
  let skillsChart = null;

  async function loadDashboard() {
    try {
      const stats = await apiFetch("/api/dashboard/stats");

      animateValue(document.getElementById("statTotalUploaded"), stats.total_resumes_uploaded);
      animateValue(document.getElementById("statTotalAnalysed"), stats.total_resumes_analysed);
      animateValue(document.getElementById("statShortlisted"), stats.shortlisted_candidates);
      animateValue(document.getElementById("statAvgScore"), stats.average_matching_score, "%", 1);
      animateValue(
        document.getElementById("statManualReview"),
        stats.candidates_needing_manual_review
      );

      renderRankingChart(stats.candidate_ranking || []);
      renderSkillsChart(stats.skills_distribution || []);
      renderRecentActivity(stats.recent_activity || []);
      renderRecentJobs(stats.recent_jobs || []);
    } catch (err) {
      showToast(`Failed to load dashboard data: ${err.message}`, "error");
    }
  }

  function renderRankingChart(items) {
    const wrap = document.getElementById("rankingChartWrap");
    const empty = document.getElementById("rankingEmpty");

    if (!items.length) {
      wrap.style.display = "none";
      empty.style.display = "block";
      return;
    }

    wrap.style.display = "block";
    empty.style.display = "none";

    const ctx = document.getElementById("rankingChart").getContext("2d");
    if (rankingChart) rankingChart.destroy();

    const labels = items.map((c) => `${c.name} (${c.candidate_code})`);
    const scores = items.map((c) => c.matching_score);

    const gradient = ctx.createLinearGradient(0, 0, 400, 0);
    gradient.addColorStop(0, "rgba(139, 92, 246, 0.88)");
    gradient.addColorStop(1, "rgba(6, 182, 212, 0.88)");

    rankingChart = new Chart(ctx, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Matching Score (%)",
            data: scores,
            backgroundColor: gradient,
            borderRadius: 6,
            borderSkipped: false,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: "#0f172a",
            borderColor: "rgba(139, 92, 246, 0.5)",
            borderWidth: 1,
          },
        },
        scales: {
          x: {
            min: 0,
            max: 100,
            grid: { color: "rgba(148, 163, 184, 0.1)" },
            ticks: { color: "#94a3b8" },
          },
          y: {
            grid: { display: false },
            ticks: { color: "#e2e8f0", font: { size: 12 } },
          },
        },
      },
    });
  }

  function renderSkillsChart(skills) {
    const wrap = document.getElementById("skillsChartWrap");
    const empty = document.getElementById("skillsEmpty");

    if (!skills.length) {
      wrap.style.display = "none";
      empty.style.display = "block";
      return;
    }

    wrap.style.display = "block";
    empty.style.display = "none";

    const ctx = document.getElementById("skillsChart").getContext("2d");
    if (skillsChart) skillsChart.destroy();

    const palette = [
      "#8b5cf6",
      "#6366f1",
      "#3b82f6",
      "#06b6d4",
      "#10b981",
      "#f59e0b",
      "#ec4899",
      "#a855f7",
      "#38bdf8",
      "#14b8a6",
    ];

    skillsChart = new Chart(ctx, {
      type: "doughnut",
      data: {
        labels: skills.map((s) => s.skill),
        datasets: [
          {
            data: skills.map((s) => s.count),
            backgroundColor: skills.map((_, i) => palette[i % palette.length]),
            borderColor: "#0b1224",
            borderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "62%",
        plugins: {
          legend: {
            position: "right",
            labels: {
              color: "#cbd5e1",
              boxWidth: 12,
              padding: 12,
              font: { size: 12 },
            },
          },
        },
      },
    });
  }

  function renderRecentActivity(items) {
    const container = document.getElementById("recentActivityContainer");
    if (!items.length) {
      container.innerHTML = `
        <div class="empty-state" style="padding:26px 12px;">
          <i class="fa-solid fa-inbox"></i>
          <h3>No Screening Activity Yet</h3>
          <p>Results from your AI resume screening batches will appear here in real time.</p>
        </div>
      `;
      return;
    }

    container.innerHTML = `
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Candidate</th>
              <th>Role</th>
              <th>Score</th>
              <th>Status</th>
              <th>When</th>
            </tr>
          </thead>
          <tbody>
            ${items
              .map(
                (item) => `
              <tr>
                <td>
                  <div style="font-weight:600;">${escapeHtml(item.candidate_name)}</div>
                  <div style="font-size:11.5px; color:var(--text-muted);">${escapeHtml(item.candidate_code)}</div>
                </td>
                <td>${escapeHtml(item.job_title)}</td>
                <td><strong style="color:var(--accent-cyan);">${item.matching_score}%</strong></td>
                <td><span class="badge ${getStatusBadgeClass(item.candidate_status)}">${escapeHtml(item.candidate_status)}</span></td>
                <td style="font-size:12px; color:var(--text-muted);">${formatDate(item.created_at)}</td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  function renderRecentJobs(jobs) {
    const container = document.getElementById("recentJobsContainer");
    if (!jobs.length) {
      container.innerHTML = `
        <div class="empty-state" style="padding:22px 12px;">
          <i class="fa-solid fa-file-circle-plus"></i>
          <h3>No Saved Job Descriptions</h3>
          <p>Generate a job description or run a resume screening batch to see roles here.</p>
        </div>
      `;
      return;
    }

    container.innerHTML = `
      <div style="display:flex; flex-direction:column; gap:10px;">
        ${jobs
          .map(
            (job) => `
          <div style="padding:12px 14px; border-radius:10px; background:rgba(9,14,30,0.65); border:1px solid var(--border-subtle); display:flex; justify-content:space-between; align-items:center; gap:12px;">
            <div>
              <div style="font-weight:600; font-size:14px;">${escapeHtml(job.title)}</div>
              <div style="font-size:12px; color:var(--text-secondary);">
                ${escapeHtml(job.company_name || "Internal Role")}
                ${job.location ? ` • ${escapeHtml(job.location)}` : ""}
                ${job.job_type ? ` • ${escapeHtml(job.job_type)}` : ""}
              </div>
            </div>
            <a href="screening.html?job_id=${job.id}" class="btn btn-secondary btn-sm">Screen</a>
          </div>
        `
          )
          .join("")}
      </div>
    `;
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadDashboard();
    const refreshBtn = document.getElementById("refreshDashboardBtn");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", () => {
        loadDashboard();
        showToast("Dashboard refreshed from SQLite.", "info");
      });
    }
  });
})();
