/* Shared frontend utilities for HireGenius AI */

(function () {
  const isLocalStaticPreview =
    window.location.protocol === "file:" ||
    ((window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost") &&
      window.location.port !== "8000" &&
      window.location.port !== "");

  const API_BASE = isLocalStaticPreview ? "http://127.0.0.1:8000" : "";

  function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  async function apiFetch(path, options = {}) {
    const url = `${API_BASE}${path}`;
    const response = await fetch(url, options);
    let data = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      data = await response.json();
    } else {
      const text = await response.text();
      data = { detail: text };
    }

    if (!response.ok) {
      const detail = (data && (data.detail || data.message)) || `Request failed (${response.status})`;
      throw new Error(detail);
    }
    return data;
  }

  function showToast(message, type = "info") {
    let container = document.getElementById("toastContainer");
    if (!container) {
      container = document.createElement("div");
      container.id = "toastContainer";
      container.className = "toast-container";
      document.body.appendChild(container);
    }

    const iconMap = {
      success: "fa-circle-check",
      error: "fa-circle-exclamation",
      info: "fa-circle-info",
    };
    const colorMap = {
      success: "#34d399",
      error: "#f87171",
      info: "#38bdf8",
    };

    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.innerHTML = `
      <i class="fa-solid ${iconMap[type] || iconMap.info}" style="color:${colorMap[type] || colorMap.info}; font-size:16px;"></i>
      <span>${escapeHtml(message)}</span>
    `;
    container.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(8px)";
      toast.style.transition = "all 0.2s ease";
      setTimeout(() => toast.remove(), 220);
    }, 4200);
  }

  function getStatusBadgeClass(status) {
    const s = (status || "").toLowerCase();
    if (s === "shortlisted") return "badge-shortlisted";
    if (s === "rejected") return "badge-rejected";
    if (s === "manual review") return "badge-review";
    if (s === "analysed") return "badge-analysed";
    return "badge-pending";
  }

  function formatDate(isoStr) {
    if (!isoStr) return "—";
    try {
      const d = new Date(isoStr);
      return d.toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return isoStr;
    }
  }

  function animateValue(el, targetValue, suffix = "", decimals = 0) {
    if (!el) return;
    const end = Number(targetValue) || 0;
    const duration = 550;
    const startTime = performance.now();

    function step(now) {
      const progress = Math.min((now - startTime) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      const current = end * eased;
      el.textContent = `${current.toFixed(decimals)}${suffix}`;
      if (progress < 1) {
        requestAnimationFrame(step);
      } else {
        el.textContent = `${end.toFixed(decimals)}${suffix}`;
      }
    }
    requestAnimationFrame(step);
  }

  async function refreshSidebarHealth(forceRefresh = false) {
    const dot = document.getElementById("aiStatusDot");
    const label = document.getElementById("aiStatusText");
    if (!dot || !label) return null;

    try {
      const health = await apiFetch(`/api/health${forceRefresh ? "?refresh=true" : ""}`);
      if (health.ai_connected === true) {
        dot.className = "status-dot online";
        label.textContent = "Gemini API Connected";
        label.title = `Verified model: ${health.gemini_model}`;
      } else if (!health.ai_key_present) {
        dot.className = "status-dot offline";
        label.textContent = "API Key Not Configured";
        label.title = health.ai_error || "Set GEMINI_API_KEY in HireGenius-AI/.env";
      } else {
        dot.className = "status-dot offline";
        label.textContent = health.ai_status_label || "Gemini Connection Failed";
        label.title = health.ai_error || "Gemini connection test failed";
      }
      return health;
    } catch {
      dot.className = "status-dot offline";
      label.textContent = "Backend Offline";
      return null;
    }
  }

  async function initSidebarHealth() {
    const menuBtn = document.getElementById("mobileMenuBtn");
    const sidebar = document.getElementById("sidebar");
    if (menuBtn && sidebar) {
      menuBtn.addEventListener("click", () => sidebar.classList.toggle("open"));
    }

    const pill = document.querySelector(".ai-status-pill");
    if (pill) {
      pill.style.cursor = "pointer";
      pill.title = "Click to re-test Gemini API connection";
      pill.addEventListener("click", async () => {
        const label = document.getElementById("aiStatusText");
        if (label) label.textContent = "Testing Gemini API...";
        const h = await refreshSidebarHealth(true);
        if (h && h.ai_connected) {
          showToast(`Gemini API Connected (${h.gemini_model})`, "success");
        } else if (h && h.ai_error) {
          showToast(h.ai_error, "error");
        }
      });
    }

    await refreshSidebarHealth(false);
  }

  document.addEventListener("DOMContentLoaded", initSidebarHealth);

  window.HireGenius = {
    API_BASE,
    apiFetch,
    escapeHtml,
    showToast,
    getStatusBadgeClass,
    formatDate,
    animateValue,
    refreshSidebarHealth,
  };
})();
