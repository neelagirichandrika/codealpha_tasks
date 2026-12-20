// Vanilla JavaScript controller for the Data Redundancy Removal System dashboard.

const DEMO_PRESETS = {
  clean: {
    full_name: "Rahul Sharma",
    email: "rahul.sharma@gmail.com",
    phone: "+91 98765-43210",
    city: "Pune",
    organization: "CodeAlpha",
  },
  exact: {
    full_name: "rahul   sharma",
    email: "RAHUL.SHARMA@gmail.com",
    phone: "919876543210",
    city: "pune",
    organization: "CodeAlpha",
  },
  typo: {
    full_name: "Rahul Shrama",
    email: "rahul.sharma2@gmail.com",
    phone: "9876543211",
    city: "Pune",
    organization: "CodeAlpha",
  },
  phone: {
    full_name: "Priya Sharma",
    email: "priya.sharma@gmail.com",
    phone: "9876543210",
    city: "Pune",
    organization: "Family",
  },
  invalid: {
    full_name: "A",
    email: "not-an-email",
    phone: "12345",
    city: "Pune",
    organization: "Test",
  },
};

// Escape untrusted text before inserting into HTML strings.
function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatDateTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? escapeHtml(iso) : d.toLocaleString();
}

function badgeClass(label) {
  return `badge badge-${String(label || "").toLowerCase()}`;
}

function formatScore(score) {
  if (score === null || score === undefined) return "—";
  return Number(score).toFixed(2);
}

// Health check badge
async function checkHealth() {
  const badge = document.getElementById("health-badge");
  try {
    const res = await fetch("/health");
    const data = await res.json();
    if (res.ok && data.database === "connected") {
      badge.textContent = "DB Connected";
      badge.className = "health-badge health-ok";
    } else {
      badge.textContent = "DB Disconnected";
      badge.className = "health-badge health-down";
    }
  } catch {
    badge.textContent = "API Unreachable";
    badge.className = "health-badge health-down";
  }
}

// KPI cards
async function loadStats() {
  try {
    const res = await fetch("/stats");
    if (!res.ok) return;
    const stats = await res.json();
    document.getElementById("kpi-verified").textContent = stats.verified_records;
    document.getElementById("kpi-accepted").textContent = stats.accepted_count;
    document.getElementById("kpi-duplicates").textContent = stats.rejected_duplicate_count;
    document.getElementById("kpi-invalid").textContent = stats.rejected_invalid_count;
    document.getElementById("kpi-pending").textContent = stats.pending_reviews_count;

    const tabBadge = document.getElementById("review-tab-badge");
    tabBadge.textContent = stats.pending_reviews_count;
    tabBadge.classList.toggle("hidden", stats.pending_reviews_count === 0);
  } catch (err) {
    console.error("Failed to load stats:", err);
  }
}

// Tabs
function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });

  if (tabName === "verified") loadVerifiedRecords();
  if (tabName === "reviews") loadReviews();
  if (tabName === "audit") loadAuditLogs();
}

// Show submission outcome banner
function showSubmitBanner(variant, title, message, details = []) {
  const el = document.getElementById("submit-result");
  const listHtml = details.length
    ? `<ul>${details.map((d) => `<li>${escapeHtml(d)}</li>`).join("")}</ul>`
    : "";
  el.className = `result-banner banner-${variant}`;
  el.innerHTML = `<strong>${escapeHtml(title)}</strong><span>${escapeHtml(message)}</span>${listHtml}`;
}

// Single record submission
async function submitRecord(payload) {
  const res = await fetch("/records", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  return { status: res.status, data };
}

async function handleFormSubmit(event) {
  event.preventDefault();
  const submitBtn = document.getElementById("submit-btn");
  submitBtn.disabled = true;

  const payload = {
    full_name: document.getElementById("full_name").value,
    email: document.getElementById("email").value,
    phone: document.getElementById("phone").value,
    city: document.getElementById("city").value || null,
    organization: document.getElementById("organization").value || null,
  };

  try {
    const { status, data } = await submitRecord(payload);

    if (status === 201) {
      showSubmitBanner(
        "success",
        `ACCEPTED (${data.reason_code})`,
        `${data.message} Similarity score: ${formatScore(data.similarity_score)}.`
      );
    } else if (status === 202) {
      showSubmitBanner(
        "warning",
        `FLAGGED FOR REVIEW (${data.reason_code})`,
        `${data.message} Similarity score: ${formatScore(data.similarity_score)}. Open the Review Queue tab to decide.`
      );
    } else if (status === 409) {
      showSubmitBanner(
        "danger",
        `REJECTED DUPLICATE (${data.reason_code})`,
        data.message
      );
    } else if (status === 422) {
      const fieldErrors = (data.errors || []).map((err) => {
        const field = (err.loc || []).filter((p) => p !== "body").join(".") || "field";
        return `${field}: ${err.msg}`;
      });
      showSubmitBanner(
        "danger",
        `REJECTED INVALID (${data.reason_code || "VALIDATION_ERROR"})`,
        data.message || "Validation failed before duplicate detection.",
        fieldErrors
      );
    } else {
      showSubmitBanner("danger", "Unexpected Error", data.detail || "Could not process request.");
    }

    await loadStats();
  } catch (err) {
    showSubmitBanner("danger", "Network Error", `Could not reach API: ${err.message}`);
  } finally {
    submitBtn.disabled = false;
  }
}

// Parse basic CSV lines (handles quoted fields cleanly)
function parseCsvLine(line) {
  const result = [];
  let current = "";
  let inQuotes = false;

  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"' && inQuotes && line[i + 1] === '"') {
      current += '"';
      i++;
    } else if (ch === '"') {
      inQuotes = !inQuotes;
    } else if (ch === "," && !inQuotes) {
      result.push(current.trim());
      current = "";
    } else {
      current += ch;
    }
  }
  result.push(current.trim());
  return result;
}

async function handleCsvUpload() {
  const input = document.getElementById("csv-input");
  const uploadBtn = document.getElementById("csv-upload-btn");
  const summaryEl = document.getElementById("csv-summary");
  const file = input.files?.[0];
  if (!file) return;

  uploadBtn.disabled = true;
  uploadBtn.textContent = "Processing…";

  try {
    const text = await file.text();
    const lines = text
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line.length > 0);

    if (lines.length < 2) {
      summaryEl.classList.remove("hidden");
      summaryEl.innerHTML = `<div class="result-banner banner-danger">CSV must contain a header row and at least one data row.</div>`;
      return;
    }

    const headers = parseCsvLine(lines[0]).map((h) => h.toLowerCase());
    const counts = { ACCEPTED: 0, FLAGGED_REVIEW: 0, REJECTED_DUPLICATE: 0, REJECTED_INVALID: 0 };
    const rowItems = [];

    for (let i = 1; i < lines.length; i++) {
      const values = parseCsvLine(lines[i]);
      const row = {};
      headers.forEach((h, idx) => {
        row[h] = values[idx] ?? "";
      });
      const payload = {
        full_name: row.full_name || "",
        email: row.email || "",
        phone: row.phone || "",
        city: row.city || null,
        organization: row.organization || null,
      };
      const { data } = await submitRecord(payload);
      const outcome = data.status || "REJECTED_INVALID";
      counts[outcome] = (counts[outcome] || 0) + 1;
      rowItems.push(
        `<li><span><strong>#${i}</strong> ${escapeHtml(payload.full_name || "(blank)")}</span>` +
          `<span class="${badgeClass(outcome)}">${escapeHtml(outcome)}</span></li>`
      );
    }

    summaryEl.classList.remove("hidden");
    summaryEl.innerHTML = `
      <div class="csv-counts">
        <span class="badge badge-accepted">Accepted: ${counts.ACCEPTED}</span>
        <span class="badge badge-flagged_review">Flagged: ${counts.FLAGGED_REVIEW}</span>
        <span class="badge badge-rejected_duplicate">Duplicate: ${counts.REJECTED_DUPLICATE}</span>
        <span class="badge badge-rejected_invalid">Invalid: ${counts.REJECTED_INVALID}</span>
      </div>
      <ul class="csv-row-list">${rowItems.join("")}</ul>
    `;
    await loadStats();
  } catch (err) {
    summaryEl.classList.remove("hidden");
    summaryEl.innerHTML = `<div class="result-banner banner-danger">Failed to process CSV: ${escapeHtml(err.message)}</div>`;
  } finally {
    uploadBtn.disabled = false;
    uploadBtn.textContent = "Process CSV Rows";
  }
}

// Verified records table
async function loadVerifiedRecords() {
  const tbody = document.getElementById("verified-tbody");
  const search = document.getElementById("verified-search").value.trim();
  const url = search
    ? `/records?search=${encodeURIComponent(search)}`
    : "/records";

  try {
    const res = await fetch(url);
    const records = await res.json();
    if (!records.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">No verified records found.</td></tr>`;
      return;
    }

    tbody.innerHTML = records
      .map(
        (r) => `
      <tr>
        <td><strong>${escapeHtml(r.full_name)}</strong></td>
        <td>${escapeHtml(r.email)}</td>
        <td>${escapeHtml(r.phone)}</td>
        <td>${escapeHtml(r.city || "—")}</td>
        <td>${escapeHtml(r.organization || "—")}</td>
        <td class="mono" title="${escapeHtml(r.record_hash)}">${escapeHtml(r.record_hash.slice(0, 10))}…</td>
        <td>${formatDateTime(r.created_at)}</td>
      </tr>`
      )
      .join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">Error loading records: ${escapeHtml(err.message)}</td></tr>`;
  }
}

// Compare helper for highlighting matching values side-by-side
function sameField(a, b, digitsOnly = false) {
  if (!a || !b) return false;
  if (digitsOnly) {
    const da = String(a).replace(/\D/g, "");
    const db = String(b).replace(/\D/g, "");
    if (!da || !db) return false;
    return da === db || (da.length >= 10 && db.length >= 10 && da.slice(-10) === db.slice(-10));
  }
  return String(a).trim().toLowerCase() === String(b).trim().toLowerCase();
}

function renderCompareBox(title, data, other, isExisting = false) {
  const fields = [
    ["Name", "full_name", false],
    ["Email", "email", false],
    ["Phone", "phone", true],
    ["City", "city", false],
    ["Organization", "organization", false],
  ];
  const rows = fields
    .map(([label, key, isPhone]) => {
      const val = data?.[key] || "—";
      const match = other ? sameField(data?.[key], other?.[key], isPhone) : false;
      return `<div class="compare-row ${match ? "is-match" : ""}">
        <span class="compare-key">${label}</span>
        <span>${escapeHtml(val)}</span>
      </div>`;
    })
    .join("");
  return `<div class="compare-box"><h3>${escapeHtml(title)}${isExisting ? " (Verified)" : ""}</h3>${rows}</div>`;
}

// Review queue
async function loadReviews() {
  const listEl = document.getElementById("reviews-list");
  const statusFilter = document.getElementById("review-status-filter").value;

  try {
    const res = await fetch(`/reviews?status=${encodeURIComponent(statusFilter)}`);
    const reviews = await res.json();
    if (!reviews.length) {
      listEl.innerHTML = `<div class="empty-state">No review items match "${escapeHtml(statusFilter)}".</div>`;
      return;
    }

    listEl.innerHTML = reviews
      .map((item) => {
        const isPending = item.status === "PENDING";
        const controls = isPending
          ? `<div class="review-actions">
              <input type="text" class="review-note-input" id="note-${escapeHtml(item.id)}" placeholder="Optional reviewer note (e.g. Shared family phone)" />
              <div class="review-btn-group">
                <button type="button" class="btn btn-approve" data-action="approve" data-id="${escapeHtml(item.id)}">
                  ✓ Approve as Unique
                </button>
                <button type="button" class="btn btn-reject" data-action="reject" data-id="${escapeHtml(item.id)}">
                  ✕ Confirm Duplicate
                </button>
              </div>
            </div>`
          : `<div class="review-actions">
              <span class="kpi-hint">Reviewed by <strong>${escapeHtml(item.reviewed_by || "Reviewer")}</strong> on ${formatDateTime(item.reviewed_at)}</span>
            </div>`;

        return `
        <article class="review-card">
          <div class="review-card-top">
            <div class="review-meta">
              <span class="${badgeClass(item.status)}">${escapeHtml(item.status)}</span>
              <span class="score-pill">Similarity: ${formatScore(item.similarity_score)}</span>
            </div>
            <span class="kpi-hint">Queued: ${formatDateTime(item.created_at)}</span>
          </div>
          <p class="review-reason">${escapeHtml(item.match_reason)}</p>
          <div class="compare-grid">
            ${renderCompareBox("Incoming Record", item.incoming_payload, item.matched_record, false)}
            ${renderCompareBox("Matched Record", item.matched_record || {}, item.incoming_payload, true)}
          </div>
          ${controls}
        </article>`;
      })
      .join("");
  } catch (err) {
    listEl.innerHTML = `<div class="empty-state">Error loading reviews: ${escapeHtml(err.message)}</div>`;
  }
}

async function handleReviewAction(reviewId, action) {
  const noteEl = document.getElementById(`note-${reviewId}`);
  const note = noteEl ? noteEl.value.trim() : "";

  try {
    const res = await fetch(`/reviews/${reviewId}/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        reviewed_by: "Dashboard Reviewer",
        note: note || null,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.detail || "Could not complete review action.");
      return;
    }
    await Promise.all([loadStats(), loadReviews()]);
  } catch (err) {
    alert(`Network error: ${err.message}`);
  }
}

// Audit log table
async function loadAuditLogs() {
  const tbody = document.getElementById("audit-tbody");
  const eventType = document.getElementById("audit-event-filter").value;
  const url = eventType
    ? `/audit-logs?event_type=${encodeURIComponent(eventType)}`
    : "/audit-logs";

  try {
    const res = await fetch(url);
    const logs = await res.json();
    if (!logs.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">No audit events found.</td></tr>`;
      return;
    }

    tbody.innerHTML = logs
      .map((entry) => {
        const snap = entry.payload_snapshot || {};
        const submitted = [snap.full_name, snap.email].filter(Boolean).join(" · ") || JSON.stringify(snap);
        return `
        <tr>
          <td style="white-space: nowrap;">${formatDateTime(entry.created_at)}</td>
          <td><span class="${badgeClass(entry.event_type)}">${escapeHtml(entry.event_type)}</span></td>
          <td class="mono">${escapeHtml(entry.reason_code)}</td>
          <td>${escapeHtml(entry.decision_source)}</td>
          <td>${escapeHtml(submitted)}</td>
          <td>${formatScore(entry.similarity_score)}</td>
          <td>${escapeHtml(entry.details || "—")}</td>
        </tr>`;
      })
      .join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">Error loading audit log: ${escapeHtml(err.message)}</td></tr>`;
  }
}

// Wire up event listeners on page load
document.addEventListener("DOMContentLoaded", () => {
  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Demo presets
  document.querySelectorAll(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = DEMO_PRESETS[btn.dataset.preset];
      if (!preset) return;
      Object.entries(preset).forEach(([key, val]) => {
        const input = document.getElementById(key);
        if (input) input.value = val;
      });
      document.getElementById("submit-result").classList.add("hidden");
    });
  });

  // Record form
  document.getElementById("record-form").addEventListener("submit", handleFormSubmit);
  document.getElementById("reset-btn").addEventListener("click", () => {
    document.getElementById("submit-result").classList.add("hidden");
  });

  // CSV upload
  const csvInput = document.getElementById("csv-input");
  const csvBtn = document.getElementById("csv-upload-btn");
  csvInput.addEventListener("change", () => {
    csvBtn.disabled = !csvInput.files?.length;
  });
  csvBtn.addEventListener("click", handleCsvUpload);

  // Verified search & refresh
  let searchTimer = null;
  document.getElementById("verified-search").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadVerifiedRecords, 220);
  });
  document.getElementById("refresh-verified-btn").addEventListener("click", loadVerifiedRecords);

  // Reviews filter, refresh & delegated Approve/Reject buttons
  document.getElementById("review-status-filter").addEventListener("change", loadReviews);
  document.getElementById("refresh-reviews-btn").addEventListener("click", loadReviews);
  document.getElementById("reviews-list").addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-action]");
    if (!btn) return;
    handleReviewAction(btn.dataset.id, btn.dataset.action);
  });

  // Audit filter & refresh
  document.getElementById("audit-event-filter").addEventListener("change", loadAuditLogs);
  document.getElementById("refresh-audit-btn").addEventListener("click", loadAuditLogs);

  // Initial load
  checkHealth();
  loadStats();
});
