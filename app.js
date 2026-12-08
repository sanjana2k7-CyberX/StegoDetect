(() => {
  "use strict";

  const state = {
    items: [],
    activeId: null,
    selectedCompareIds: new Set(),
    histMode: "combined",
    lsbChannel: "all",
  };

  const uploadSection = document.getElementById("uploadSection");
  const queueSection = document.getElementById("queueSection");
  const analysisWorkspace = document.getElementById("analysisWorkspace");

  const dropZone = document.getElementById("dropZone");
  const fileInput = document.getElementById("fileInput");
  const btnAddMore = document.getElementById("btnAddMore");
  const btnAnalyzeSample = document.getElementById("btnAnalyzeSample");
  const statusText = document.getElementById("statusText");
  const uploadFeedback = document.getElementById("uploadFeedback");

  const evidenceList = document.getElementById("evidenceList");
  const queueCount = document.getElementById("queueCount");
  const compareCount = document.getElementById("compareCount");
  const btnSelectAllCompare = document.getElementById("btnSelectAllCompare");
  const btnCompareNav = document.getElementById("btnCompareNav");
  const btnExportCsv = document.getElementById("btnExportCsv");
  const btnExportPdf = document.getElementById("btnExportPdf");
  const btnExportCompareCsv = document.getElementById("btnExportCompareCsv");
  const btnExportComparePdf = document.getElementById("btnExportComparePdf");

  const metaFilename = document.getElementById("metaFilename");
  const metaFormat = document.getElementById("metaFormat");
  const metaDimensions = document.getElementById("metaDimensions");
  const metaSize = document.getElementById("metaSize");
  const metaReliability = document.getElementById("metaReliability");
  const metaSha256 = document.getElementById("metaSha256");

  const verdictBadge = document.getElementById("verdictBadge");
  const verdictSummary = document.getElementById("verdictSummary");
  const verdictConfidence = document.getElementById("verdictConfidence");
  const verdictRawScore = document.getElementById("verdictRawScore");
  const riskScoreBox = document.getElementById("riskScoreBox");
  const riskScoreValue = document.getElementById("riskScoreValue");
  const riskMeter = document.getElementById("riskMeter");
  const riskLevelText = document.getElementById("riskLevelText");

  const limitationSummary = document.getElementById("limitationSummary");
  const limitationList = document.getElementById("limitationList");

  const lsbChannelSelect = document.getElementById("lsbChannelSelect");
  const imgOriginalPreview = document.getElementById("imgOriginalPreview");
  const imgLsbPreview = document.getElementById("imgLsbPreview");
  const lsbCaption = document.getElementById("lsbCaption");
  const indicatorsBody = document.getElementById("indicatorsBody");
  const channelCardsGrid = document.getElementById("channelCardsGrid");

  const imgHistogramPlot = document.getElementById("imgHistogramPlot");
  const imgChiPlot = document.getElementById("imgChiPlot");

  const compareEmptyNotice = document.getElementById("compareEmptyNotice");
  const compareResultsWrap = document.getElementById("compareResultsWrap");
  const imgCompareChart = document.getElementById("imgCompareChart");
  const compareTableBody = document.getElementById("compareTableBody");

  function setBusy(busy, message = "") {
    statusText.textContent = busy ? message : "";
  }

  function showFeedback(message, type = "info") {
    if (!message) {
      uploadFeedback.classList.add("hidden");
      uploadFeedback.textContent = "";
      return;
    }
    uploadFeedback.textContent = message;
    uploadFeedback.className = `notice ${type === "error" ? "notice-error" : "notice-info"}`;
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function getActiveItem() {
    return state.items.find((item) => item.id === state.activeId) || null;
  }

  function switchTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${tabName}`);
    });
    if (tabName === "compare") {
      refreshComparisonView();
    }
  }

  async function uploadFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;

    showFeedback("", "info");
    setBusy(true, `Analyzing ${files.length} image${files.length > 1 ? "s" : ""}...`);

    const formData = new FormData();
    files.forEach((file) => formData.append("files", file));

    try {
      const resp = await fetch("/api/analyze", { method: "POST", body: formData });
      const data = await resp.json();

      if (!resp.ok) {
        uploadSection.classList.remove("hidden");
        showFeedback(data.error || "Could not analyze image.", "error");
        return;
      }

      if (data.items && data.items.length) {
        ingestAnalyzedItems(data.items);
      }

      if (data.errors && data.errors.length) {
        const msg = data.errors.map((e) => `${e.filename}: ${e.error}`).join(" | ");
        uploadSection.classList.remove("hidden");
        showFeedback(msg, "error");
      }
    } catch (err) {
      uploadSection.classList.remove("hidden");
      showFeedback(`Upload failed: ${err.message}`, "error");
    } finally {
      setBusy(false);
      fileInput.value = "";
    }
  }

  async function analyzeSample() {
    showFeedback("", "info");
    setBusy(true, "Analyzing sample image...");
    try {
      const resp = await fetch("/api/analyze-sample", { method: "POST" });
      const data = await resp.json();
      if (!resp.ok) {
        showFeedback(data.error || "Unable to analyze sample image.", "error");
        return;
      }
      ingestAnalyzedItems(data.items);
    } catch (err) {
      showFeedback(`Request failed: ${err.message}`, "error");
    } finally {
      setBusy(false);
    }
  }

  function ingestAnalyzedItems(newItems) {
    newItems.forEach((item) => state.items.unshift(item));
    if (newItems.length > 0) {
      state.activeId = newItems[0].id;
    }
    if (newItems.length >= 2) {
      newItems.forEach((it) => state.selectedCompareIds.add(it.id));
    }
    renderAll();
  }

  async function deleteItem(itemId) {
    try {
      await fetch(`/api/items/${encodeURIComponent(itemId)}`, { method: "DELETE" });
    } catch (_) {
      // Ignore transient cleanup failure
    }
    state.items = state.items.filter((it) => it.id !== itemId);
    state.selectedCompareIds.delete(itemId);
    if (state.activeId === itemId) {
      state.activeId = state.items.length ? state.items[0].id : null;
    }
    renderAll();
  }

  function renderQueue() {
    const hasItems = state.items.length > 0;
    uploadSection.classList.toggle("hidden", hasItems);
    queueSection.classList.toggle("hidden", !hasItems);

    queueCount.textContent = String(state.items.length);
    btnSelectAllCompare.classList.toggle("hidden", state.items.length < 2);

    const compIds = Array.from(state.selectedCompareIds).filter((id) =>
      state.items.some((it) => it.id === id)
    );
    compareCount.textContent = String(compIds.length);
    btnCompareNav.classList.toggle("hidden", compIds.length < 2);

    const active = getActiveItem();
    btnExportCsv.classList.toggle("hidden", !active);
    btnExportPdf.classList.toggle("hidden", !active);

    if (!hasItems) {
      evidenceList.innerHTML = "";
      return;
    }

    evidenceList.innerHTML = "";
    state.items.forEach((item) => {
      const chip = document.createElement("div");
      chip.className = `queue-chip${item.id === state.activeId ? " active" : ""}`;

      const assess = item.assessment;
      let tagClass = "tag-clean";
      let tagText = "Clean";
      if (assess.detected) {
        tagClass = "tag-risk";
        tagText = `Risk ${assess.risk_score}`;
      } else if (assess.risk_level === "Inconclusive") {
        tagClass = "tag-warn";
        tagText = "Lossy";
      }

      const checked = state.selectedCompareIds.has(item.id) ? "checked" : "";
      chip.innerHTML = `
        <input type="checkbox" class="compare-check" ${checked} aria-label="Compare ${escapeHtml(item.metadata.filename)}" />
        <img class="chip-thumb" src="/api/image/${encodeURIComponent(item.id)}/preview" alt="" />
        <span class="chip-name" title="${escapeHtml(item.metadata.filename)}">${escapeHtml(item.metadata.filename)}</span>
        <span class="chip-tag ${tagClass}">${tagText}</span>
        <button type="button" class="chip-close" title="Remove">&times;</button>
      `;

      const cb = chip.querySelector(".compare-check");
      cb.addEventListener("click", (e) => e.stopPropagation());
      cb.addEventListener("change", (e) => {
        if (e.target.checked) state.selectedCompareIds.add(item.id);
        else state.selectedCompareIds.delete(item.id);
        renderQueue();
        if (document.getElementById("tab-compare").classList.contains("active")) {
          refreshComparisonView();
        }
      });

      chip.querySelector(".chip-close").addEventListener("click", (e) => {
        e.stopPropagation();
        deleteItem(item.id);
      });

      chip.addEventListener("click", () => {
        state.activeId = item.id;
        renderAll();
      });

      evidenceList.appendChild(chip);
    });
  }

  function renderActiveItem() {
    const item = getActiveItem();
    if (!item) {
      analysisWorkspace.classList.add("hidden");
      return;
    }

    analysisWorkspace.classList.remove("hidden");

    const { metadata, assessment, statistics, lsb, chi_square } = item;
    const fa = metadata.format_assessment;

    metaFilename.textContent = metadata.filename;
    metaFormat.textContent = `${fa.format_name} (${fa.compression_type})`;
    metaDimensions.textContent = `${metadata.width} × ${metadata.height}`;
    metaSize.textContent = formatBytes(metadata.file_size_bytes);
    metaReliability.textContent = fa.reliability;
    metaSha256.textContent = metadata.sha256;

    if (assessment.detected) {
      verdictBadge.className = "status-pill pill-detected";
      verdictBadge.textContent = "Hidden data likely";
      riskScoreBox.classList.remove("hidden");
      riskScoreValue.textContent = String(assessment.risk_score);
      riskMeter.value = assessment.risk_score;
      riskLevelText.textContent = `${assessment.risk_level} risk`;
    } else if (assessment.risk_level === "Inconclusive") {
      verdictBadge.className = "status-pill pill-inconclusive";
      verdictBadge.textContent = "Inconclusive (lossy format)";
      riskScoreBox.classList.add("hidden");
    } else {
      verdictBadge.className = "status-pill pill-clean";
      verdictBadge.textContent = "No hidden data detected";
      riskScoreBox.classList.add("hidden");
    }

    verdictSummary.textContent = assessment.summary;
    verdictConfidence.textContent = assessment.confidence;
    verdictRawScore.textContent = `${assessment.raw_spatial_score} / 100`;

    limitationSummary.textContent = fa.summary;
    limitationList.innerHTML = fa.limitations
      .map((lim) => `<li>${escapeHtml(lim)}</li>`)
      .join("");

    imgOriginalPreview.src = `/api/image/${encodeURIComponent(item.id)}/preview`;
    updateLsbPreview(item.id);
    imgHistogramPlot.src = `/api/image/${encodeURIComponent(item.id)}/histogram?mode=${encodeURIComponent(state.histMode)}`;
    imgChiPlot.src = `/api/image/${encodeURIComponent(item.id)}/chi-plot`;

    indicatorsBody.innerHTML = assessment.indicators
      .map(
        (ind) => `
      <tr>
        <td><strong>${escapeHtml(ind.name)}</strong></td>
        <td class="mono">${escapeHtml(ind.metric)}</td>
        <td class="mono">${ind.score} / ${ind.weight}</td>
        <td><span class="ind-pill ind-${escapeHtml(ind.status)}">${escapeHtml(ind.status)}</span></td>
        <td>${escapeHtml(ind.explanation)}</td>
      </tr>
    `
      )
      .join("");

    const scopes = [
      { key: "overall", label: "Overall RGB", stat: statistics.overall, lsbData: lsb.overall, chi: null },
      { key: "Red", label: "Red Channel", stat: statistics.channels.Red, lsbData: lsb.channels.Red, chi: chi_square.Red },
      { key: "Green", label: "Green Channel", stat: statistics.channels.Green, lsbData: lsb.channels.Green, chi: chi_square.Green },
      { key: "Blue", label: "Blue Channel", stat: statistics.channels.Blue, lsbData: lsb.channels.Blue, chi: chi_square.Blue },
    ];

    channelCardsGrid.innerHTML = scopes
      .map((s) => {
        const footRight = s.chi
          ? `<span>Chi²: <strong>${s.chi.chi_square.toFixed(2)}</strong> &middot; p = <strong>${s.chi.p_value.toFixed(6)}</strong></span>`
          : `<span>Entropy: <strong>${s.lsbData.entropy.toFixed(4)}</strong> &middot; Transitions: <strong>${s.lsbData.transition_rate.toFixed(1)}%</strong></span>`;

        return `
          <article class="stat-card">
            <div class="stat-card-head">
              <div class="stat-card-title">
                <span class="dot dot-${escapeHtml(s.key)}"></span>
                <span>${escapeHtml(s.label)}</span>
              </div>
              <span class="muted-note">Dev from 50%: <strong>${s.lsbData.deviation_from_50.toFixed(2)} pp</strong></span>
            </div>

            <div class="stat-nums">
              <div class="stat-box"><span>Mean</span><strong>${s.stat.mean.toFixed(2)}</strong></div>
              <div class="stat-box"><span>Std Dev</span><strong>${s.stat.std.toFixed(2)}</strong></div>
              <div class="stat-box"><span>Min</span><strong>${s.stat.min}</strong></div>
              <div class="stat-box"><span>Max</span><strong>${s.stat.max}</strong></div>
            </div>

            <div class="lsb-row-labels">
              <span>LSB 0: ${s.lsbData.zero_percentage.toFixed(2)}%</span>
              <span>LSB 1: ${s.lsbData.one_percentage.toFixed(2)}%</span>
            </div>
            <progress class="lsb-meter" max="100" value="${s.lsbData.zero_percentage.toFixed(2)}"></progress>

            <div class="stat-foot">
              <span>Bits: <strong>${s.lsbData.total_bits.toLocaleString()}</strong></span>
              ${footRight}
            </div>
          </article>
        `;
      })
      .join("");
  }

  function updateLsbPreview(itemId) {
    const ch = state.lsbChannel;
    imgLsbPreview.src = `/api/image/${encodeURIComponent(itemId)}/lsb-plane?channel=${encodeURIComponent(ch)}`;
    lsbCaption.textContent =
      ch === "all"
        ? "Composite RGB LSB bit-plane (amplified)"
        : `${ch} channel LSB bit-plane (amplified)`;
  }

  async function refreshComparisonView() {
    const ids = Array.from(state.selectedCompareIds).filter((id) =>
      state.items.some((it) => it.id === id)
    );
    const ready = ids.length >= 2;
    btnExportCompareCsv.disabled = !ready;
    btnExportComparePdf.disabled = !ready;

    if (!ready) {
      compareEmptyNotice.classList.remove("hidden");
      compareResultsWrap.classList.add("hidden");
      return;
    }

    compareEmptyNotice.classList.add("hidden");
    compareResultsWrap.classList.remove("hidden");

    const queryIds = encodeURIComponent(ids.join(","));
    imgCompareChart.src = `/api/compare/chart?ids=${queryIds}`;

    try {
      const resp = await fetch("/api/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids }),
      });
      const data = await resp.json();
      if (!resp.ok) return;

      compareTableBody.innerHTML = data.rows
        .map((row, idx) => {
          const riskCell = row.detected
            ? `<span class="ind-pill ind-triggered">${row.risk_score}/100</span>`
            : `<span class="ind-pill ind-normal">Clean</span>`;
          const deltaText =
            idx === 0
              ? "Baseline"
              : `Risk ${row.delta_risk_vs_first >= 0 ? "+" : ""}${row.delta_risk_vs_first}, LSB ${row.delta_lsb_dev_vs_first >= 0 ? "+" : ""}${row.delta_lsb_dev_vs_first.toFixed(2)} pp`;

          return `
            <tr>
              <td><strong>${escapeHtml(row.filename)}</strong></td>
              <td>${escapeHtml(row.format)}</td>
              <td>${escapeHtml(row.risk_level)}</td>
              <td>${riskCell}</td>
              <td class="mono">${row.overall_mean.toFixed(2)} / ${row.overall_std.toFixed(2)}</td>
              <td class="mono">${row.overall_min} / ${row.overall_max}</td>
              <td class="mono">${row.lsb_zero_pct.toFixed(2)}% / ${row.lsb_one_pct.toFixed(2)}%</td>
              <td class="mono">${row.lsb_deviation.toFixed(2)} pp</td>
              <td class="mono">${row.max_chi_p.toFixed(6)}</td>
              <td class="mono">${escapeHtml(deltaText)}</td>
            </tr>
          `;
        })
        .join("");
    } catch (_) {
      // Ignore transient refresh errors
    }
  }

  function renderAll() {
    renderQueue();
    renderActiveItem();
    if (document.getElementById("tab-compare").classList.contains("active")) {
      refreshComparisonView();
    }
  }

  function triggerDownload(url) {
    const a = document.createElement("a");
    a.href = url;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("drag-active");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("drag-active"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("drag-active");
    if (e.dataTransfer && e.dataTransfer.files) uploadFiles(e.dataTransfer.files);
  });

  // Allow dropping files anywhere on the page even after the initial dropzone collapses
  document.body.addEventListener("dragover", (e) => e.preventDefault());
  document.body.addEventListener("drop", (e) => {
    if (e.target.closest("#dropZone")) return;
    e.preventDefault();
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
      uploadFiles(e.dataTransfer.files);
    }
  });

  btnAddMore.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", (e) => {
    if (e.target.files) uploadFiles(e.target.files);
  });

  if (btnAnalyzeSample) {
    btnAnalyzeSample.addEventListener("click", analyzeSample);
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  lsbChannelSelect.addEventListener("change", (e) => {
    state.lsbChannel = e.target.value;
    const item = getActiveItem();
    if (item) updateLsbPreview(item.id);
  });

  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.histMode = btn.dataset.histMode;
      const item = getActiveItem();
      if (item) {
        imgHistogramPlot.src = `/api/image/${encodeURIComponent(item.id)}/histogram?mode=${encodeURIComponent(state.histMode)}`;
      }
    });
  });

  btnSelectAllCompare.addEventListener("click", () => {
    const allSelected =
      state.items.length > 0 &&
      state.items.every((it) => state.selectedCompareIds.has(it.id));
    if (allSelected) state.selectedCompareIds.clear();
    else state.items.forEach((it) => state.selectedCompareIds.add(it.id));
    renderAll();
  });

  btnCompareNav.addEventListener("click", () => switchTab("compare"));

  btnExportCsv.addEventListener("click", () => {
    const item = getActiveItem();
    if (item) triggerDownload(`/api/export/csv?ids=${encodeURIComponent(item.id)}`);
  });

  btnExportPdf.addEventListener("click", () => {
    const item = getActiveItem();
    if (item) triggerDownload(`/api/export/pdf?ids=${encodeURIComponent(item.id)}`);
  });

  btnExportCompareCsv.addEventListener("click", () => {
    const ids = Array.from(state.selectedCompareIds);
    if (ids.length >= 2) {
      triggerDownload(`/api/export/csv?ids=${encodeURIComponent(ids.join(","))}`);
    }
  });

  btnExportComparePdf.addEventListener("click", () => {
    const ids = Array.from(state.selectedCompareIds);
    if (ids.length >= 2) {
      triggerDownload(`/api/export/pdf?ids=${encodeURIComponent(ids.join(","))}`);
    }
  });

  renderAll();
})();
