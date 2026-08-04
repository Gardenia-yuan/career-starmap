(() => {
  "use strict";

  const ROUTES = Object.freeze({
    overview: "/api/v1/platform/overview",
    parseText: "/api/v1/resumes/parse-text",
    parseUpload: "/api/v1/resumes/upload",
    diagnose: "/api/v1/matches/diagnose",
    learningPath: "/api/v1/learning-paths",
    trust: "/api/v1/trust/assess",
    graph: "/api/v1/graph/preview",
    graphNormalizedJds: "/api/v1/graph/preview/normalized-jds",
    graphAbilityChanges: "/api/v1/graph/preview/ability-changes",
    closedLoop: "/api/v1/system/closed-loop",
    graphExplore: "/api/v1/graph/explore",
    reviews: "/api/v1/reviews",
    pipelineStatus: "/api/v1/sources/pipeline/status",
    sourceRegistry: "/api/v1/sources/registry",
    normalizedJds: "/api/v1/sources/normalized-jds",
    ingestionEvents: "/api/v1/sources/ingestion-events",
    reprocessSource: "/api/v1/sources/reprocess",
  });

  const state = {
    overview: null,
    demoTarget: {},
    targetRole: null,
    resumeProfile: null,
    match: null,
    learningPath: null,
    selectedReview: null,
    reviewsLoaded: false,
    demoPreloaded: false,
    pipelineLoaded: false,
    closedLoop: null,
    panoramaGraph: null,
  };

  const q = (selector, root = document) => root.querySelector(selector);
  const qa = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const hasOwn = (value, key) => Object.prototype.hasOwnProperty.call(value, key);

  class ApiError extends Error {
    constructor(message, status = 0, details = null) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.details = details;
    }
  }

  function element(tagName, options = {}) {
    const item = document.createElement(tagName);
    if (options.className) item.className = options.className;
    if (options.text !== undefined) item.textContent = String(options.text);
    for (const [name, value] of Object.entries(options.attrs || {})) {
      if (value !== null && value !== undefined) item.setAttribute(name, String(value));
    }
    return item;
  }

  function clear(container) {
    container.replaceChildren();
  }

  function appendText(parent, tagName, text, className = "") {
    const child = element(tagName, { className, text });
    parent.append(child);
    return child;
  }

  function clamp(value, minimum = 0, maximum = 100) {
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return minimum;
    return Math.max(minimum, Math.min(maximum, numeric));
  }

  function percent(value, fraction = true) {
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return "—";
    const normalized = fraction && Math.abs(numeric) <= 1 ? numeric * 100 : numeric;
    return `${Math.round(normalized)}%`;
  }

  function formatDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return new Intl.DateTimeFormat("zh-CN", {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(date);
  }

  function stringify(value) {
    try {
      return JSON.stringify(value, null, 2);
    } catch (_error) {
      return String(value ?? "");
    }
  }

  function normalizeDetail(detail) {
    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          if (typeof item === "string") return item;
          if (!item || typeof item !== "object") return String(item);
          const location = Array.isArray(item.loc)
            ? item.loc.filter((part) => part !== "body").join(" → ")
            : "";
          const message = item.msg || item.message || stringify(item);
          return location ? `${location}：${message}` : String(message);
        })
        .join("；");
    }
    if (detail && typeof detail === "object") {
      return detail.message || detail.msg || stringify(detail);
    }
    return String(detail || "请求失败");
  }

  function reviewHeaders() {
    const token = q("#pipeline-token")?.value.trim() || q("#review-token")?.value.trim();
    return token ? { "X-Review-Token": token } : {};
  }

  async function apiFetch(path, options = {}) {
    const {
      method = "GET",
      json,
      form,
      timeout = 20000,
      reviewAuth = false,
    } = options;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeout);
    const headers = { Accept: "application/json" };
    if (reviewAuth) Object.assign(headers, reviewHeaders());
    let body;
    if (json !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(json);
    } else if (form !== undefined) {
      body = form;
    }

    try {
      const response = await fetch(path, {
        method,
        headers,
        body,
        signal: controller.signal,
        credentials: "same-origin",
      });
      const raw = await response.text();
      let payload = null;
      if (raw) {
        try {
          payload = JSON.parse(raw);
        } catch (_error) {
          if (response.ok) {
            throw new ApiError("服务返回了无法识别的响应格式，请检查网关配置。", response.status);
          }
          payload = { detail: raw.slice(0, 500) };
        }
      }

      if (!response.ok) {
        const baseMessage = normalizeDetail(payload?.detail || payload?.message || `请求失败（HTTP ${response.status}）`);
        const retryAfter = response.headers.get("Retry-After");
        const message = response.status === 429
          ? `${baseMessage}${retryAfter ? `，建议 ${retryAfter} 秒后重试` : "，请稍后重试"}`
          : baseMessage;
        throw new ApiError(message, response.status, payload);
      }
      if (payload && typeof payload === "object" && hasOwn(payload, "data")) {
        return payload.data;
      }
      return payload;
    } catch (error) {
      if (error instanceof ApiError) throw error;
      if (error?.name === "AbortError") {
        throw new ApiError("请求超时，服务可能正在处理复杂文档，请稍后重试。", 0);
      }
      throw new ApiError("无法连接到平台服务，请检查网络或服务运行状态。", 0, error);
    } finally {
      window.clearTimeout(timer);
    }
  }

  function announce(message, kind = "info") {
    const status = q("#app-status");
    status.textContent = message;
    status.classList.toggle("status-error", kind === "error");
    status.classList.toggle("status-success", kind === "success");
    status.setAttribute("role", kind === "error" ? "alert" : "status");
  }

  function showError(container, error, heading = "操作未完成") {
    clear(container);
    container.classList.add("has-result");
    const box = element("div", { className: "error-box", attrs: { role: "alert" } });
    appendText(box, "strong", heading);
    appendText(box, "p", error?.message || String(error));
    container.append(box);
  }

  function setBusy(button, busy, busyLabel = "处理中…") {
    const region = button.closest("form, section, article") || button.parentElement;
    if (busy) {
      button.dataset.originalLabel = button.textContent;
      button.textContent = busyLabel;
      button.disabled = true;
      region?.setAttribute("aria-busy", "true");
    } else {
      button.textContent = button.dataset.originalLabel || button.textContent;
      button.disabled = false;
      region?.removeAttribute("aria-busy");
    }
  }

  function focusHeading(container) {
    const heading = q("h2, h3", container);
    if (!heading) return;
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
    container.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function parseJsonInput(input, expected, label) {
    let value;
    try {
      value = JSON.parse(input.value);
    } catch (error) {
      input.focus();
      throw new Error(`${label}不是有效 JSON：${error.message}`);
    }
    if (expected === "array" && !Array.isArray(value)) {
      input.focus();
      throw new Error(`${label}必须是 JSON 数组。`);
    }
    if (expected === "object" && (!value || Array.isArray(value) || typeof value !== "object")) {
      input.focus();
      throw new Error(`${label}必须是 JSON 对象。`);
    }
    return value;
  }

  function setupTabs() {
    const tabs = qa('[role="tab"]');
    function activate(tab, focus = false) {
      tabs.forEach((item) => {
        const selected = item === tab;
        item.setAttribute("aria-selected", String(selected));
        item.tabIndex = selected ? 0 : -1;
        const panel = document.getElementById(item.getAttribute("aria-controls"));
        panel.hidden = !selected;
      });
      if (focus) tab.focus();
      if (tab.id === "tab-review" && !state.reviewsLoaded) loadReviews();
      if (tab.id === "tab-pipeline" && !state.pipelineLoaded) loadPipeline();
    }
    tabs.forEach((tab, index) => {
      tab.addEventListener("click", () => activate(tab));
      tab.addEventListener("keydown", (event) => {
        let targetIndex = null;
        if (event.key === "ArrowRight") targetIndex = (index + 1) % tabs.length;
        if (event.key === "ArrowLeft") targetIndex = (index - 1 + tabs.length) % tabs.length;
        if (event.key === "Home") targetIndex = 0;
        if (event.key === "End") targetIndex = tabs.length - 1;
        if (targetIndex !== null) {
          event.preventDefault();
          activate(tabs[targetIndex], true);
        }
      });
    });
    return (tabId) => {
      const tab = document.getElementById(tabId);
      if (tab) activate(tab, true);
    };
  }

  let switchTab = () => {};

  function firstString(...values) {
    return values.find((value) => typeof value === "string" && value.trim()) || "";
  }

  function countAvailability(value) {
    if (Array.isArray(value)) return { ready: value.length, total: value.length };
    if (!value || typeof value !== "object") return { ready: 0, total: 0 };
    const entries = Object.values(value);
    return {
      ready: entries.filter((item) => item === true || item?.available === true || item?.ready === true).length,
      total: entries.length,
    };
  }

  function metricCard(label, value, note = "") {
    const card = element("article", { className: "metric-card" });
    appendText(card, "span", label);
    appendText(card, "strong", value ?? "—");
    if (note) appendText(card, "small", note, "muted-copy");
    return card;
  }

  function layerName(item, index) {
    if (typeof item === "string") return item;
    return item?.name || item?.title || item?.layer_name || `第 ${index + 1} 层`;
  }

  function renderOverview(data) {
    const layers = Array.isArray(data.layers) ? data.layers : [];
    const layerCount = layers.length || Number(data.layers) || 7;
    const workflows = Array.isArray(data.workflows)
      ? data.workflows.length
      : Object.keys(data.workflows || {}).length;
    const availability = countAvailability(data.data_availability);
    const reviewStats = data.review_stats || {};
    const dictionary = data.dictionary || {};
    const dictionaryValue = typeof dictionary === "string"
      ? dictionary
      : dictionary.total_standard_entries ?? dictionary.resolved_version ?? dictionary.version ?? "已加载";
    const developmentRows = data.data_availability?.development_rows;
    const pendingReviews = reviewStats.by_status?.pending ?? reviewStats.pending ?? reviewStats.pending_count ?? 0;

    const metrics = q("#overview-metrics");
    clear(metrics);
    metrics.append(
      metricCard("系统层级", layerCount, "端到端数据链路"),
      metricCard(
        developmentRows === null || developmentRows === undefined ? "数据清单" : "开发验证样本",
        developmentRows ?? (availability.total ? `${availability.ready}/${availability.total}` : "已检查"),
        data.data_availability?.development_is_blind_test ? "独立盲测" : "非独立盲测，仅用于开发验证",
      ),
      metricCard("待审核", pendingReviews, "进入人工复核队列"),
      metricCard("能力字典条目", dictionaryValue, dictionary.resolved_version ? `版本 ${dictionary.resolved_version}` : (workflows ? `${workflows} 条工作流` : "生产版本")),
    );

    if (layers.length) {
      const pipeline = q("#pipeline-list");
      clear(pipeline);
      layers.forEach((layer, index) => {
        const item = element("li");
        appendText(item, "span", index + 1);
        appendText(item, "strong", layerName(layer, index));
        appendText(item, "small", typeof layer === "object" ? layer.summary || layer.description || layer.implementation_status || "已接入" : "已接入");
        pipeline.append(item);
      });
    }

    const health = q("#overview-health");
    const statusValue = data.status || data.health?.status || "ok";
    health.textContent = ["ok", "ready", "healthy"].includes(String(statusValue).toLowerCase()) ? "运行正常" : String(statusValue);
    health.classList.toggle("is-ready", ["ok", "ready", "healthy"].includes(String(statusValue).toLowerCase()));

    const graphUrl = firstString(
      data.knowledge_graph_dashboard_url,
      data.links?.knowledge_graph_dashboard,
      data.links?.knowledge_graph,
      data.services?.knowledge_graph?.dashboard_url,
      data.boundaries?.knowledge_graph_dashboard_url,
    );
    const graphLink = q("#kg-link");
    if (graphUrl) {
      graphLink.href = graphUrl;
      graphLink.hidden = false;
    } else {
      graphLink.hidden = true;
    }

    const demoReady = Boolean(data.demo_resume && data.demo_target && data.demo_trust_records);
    const demoBadge = q("#demo-ready-badge");
    demoBadge.textContent = demoReady ? "已预载" : "数据不完整";
    demoBadge.classList.toggle("is-ready", demoReady);
    demoBadge.classList.toggle("is-error", !demoReady);
    q("#demo-ready-copy").textContent = demoReady
      ? `演示岗位“${data.demo_target.role_name || data.demo_target.job_name || "目标岗位"}”及配套简历、可信度样例已载入表单。`
      : "总览接口未返回完整的演示简历、目标岗位和可信度记录，仍可手工输入。";

    q("#overview-positioning").textContent = data.positioning || "平台会明确区分可演示功能、开发验证证据与尚未联调的生产能力。";
    const boundaryList = q("#overview-boundaries");
    clear(boundaryList);
    const boundaries = Array.isArray(data.boundaries) ? data.boundaries : [];
    if (boundaries.length) {
      boundaries.forEach((boundary) => boundaryList.append(element("li", { text: boundary })));
    } else {
      boundaryList.append(element("li", { text: "当前接口未返回额外边界说明。" }));
    }

    const tokenHelp = q("#review-token-help");
    if (data.review_auth_required) {
      tokenHelp.textContent = "当前服务要求 X-Review-Token。令牌仅保存在页面内存中，刷新后清除。";
    }
  }

  function normalizeStatus(value) {
    const status = String(value || "待审核").toLowerCase();
    if (["已验证", "已批准", "verified", "approved", "supported"].includes(status)) return "已验证";
    if (["rejected", "已驳回", "驳回"].includes(status)) return "rejected";
    return "待审核";
  }

  function setSelect(select, value, fallback = "") {
    const normalized = String(value ?? "");
    select.value = qa("option", select).some((option) => option.value === normalized) ? normalized : fallback;
  }

  function addSkillRow(container, skill = {}) {
    const fragment = q("#skill-row-template").content.cloneNode(true);
    const row = q(".skill-row", fragment);
    q(".skill-name", row).value = skill.skill || skill.name || "";
    setSelect(q(".skill-status", row), normalizeStatus(skill.status), "待审核");
    setSelect(q(".skill-level", row), skill.minimum_level || skill.level || "unknown", "unknown");
    const confidence = Number(skill.confidence);
    q(".skill-confidence", row).value = Number.isFinite(confidence) ? clamp(confidence, 0, 1) : 1;
    q(".skill-evidence", row).value = Array.isArray(skill.evidence_ids) ? skill.evidence_ids.join(", ") : "";
    q(".remove-skill", row).addEventListener("click", () => row.remove());
    container.append(fragment);
  }

  function populateTarget(target, force = false) {
    if (!target || typeof target !== "object") return;
    const roleInput = q("#target-role-name");
    if (!force && roleInput.value.trim()) return;
    state.demoTarget = { ...target };
    roleInput.value = target.role_name || target.job_name || "";
    setSelect(q("#target-education"), target.minimum_education || "", "");
    q("#target-experience").value = target.minimum_experience_years ?? "";
    const requiredContainer = q("#required-skill-editor");
    const bonusContainer = q("#bonus-skill-editor");
    clear(requiredContainer);
    clear(bonusContainer);
    const required = Array.isArray(target.required_skills) ? target.required_skills : [];
    const bonus = Array.isArray(target.bonus_skills) ? target.bonus_skills : [];
    (required.length ? required : [{}]).forEach((skill) => addSkillRow(requiredContainer, skill));
    bonus.forEach((skill) => addSkillRow(bonusContainer, skill));
  }

  function extractResumeText(value) {
    if (typeof value === "string") return value;
    return value?.text || value?.resume_text || value?.content || "";
  }

  function preloadDemo(data, force = false) {
    if (!data) return;
    const resume = q("#resume-text");
    if (force || !resume.value.trim()) resume.value = extractResumeText(data.demo_resume);
    populateTarget(data.demo_target, force);
    const trustRecords = q("#trust-records");
    if ((force || !trustRecords.value.trim()) && Array.isArray(data.demo_trust_records)) {
      trustRecords.value = stringify(data.demo_trust_records);
    }
    if (Array.isArray(data.demo_normalized_jds) && (force || q("#normalized-jds-input").value === "[]")) {
      q("#normalized-jds-input").value = stringify(data.demo_normalized_jds);
    }
    if (Array.isArray(data.demo_ability_changes) && (force || q("#ability-changes-input").value === "[]")) {
      q("#ability-changes-input").value = stringify(data.demo_ability_changes);
    }
    state.demoPreloaded = true;
  }

  async function loadOverview({ forceDemo = false } = {}) {
    const button = q("#refresh-overview");
    setBusy(button, true, "刷新中…");
    try {
      const data = await apiFetch(ROUTES.overview);
      state.overview = data || {};
      renderOverview(state.overview);
      preloadDemo(state.overview, forceDemo || !state.demoPreloaded);
      announce("平台概况与演示数据已加载。", "success");
    } catch (error) {
      q("#overview-health").textContent = "读取失败";
      q("#overview-health").classList.add("is-error");
      q("#demo-ready-badge").textContent = "需手工输入";
      q("#demo-ready-badge").classList.add("is-error");
      q("#demo-ready-copy").textContent = "无法读取演示数据，其他页面仍可手工输入并调用独立接口。";
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function renderPipelineStatus(data) {
    const store = data.normalized_store || {};
    const statuses = store.events_by_status || {};
    const consumers = Array.isArray(store.consumers) ? store.consumers : [];
    const sourceHub = data.source_hub || {};
    const heartbeatFresh = (item) => {
      const seenAt = new Date(item.last_seen_at).getTime();
      return Number.isFinite(seenAt) && Date.now() - seenAt < 30000;
    };
    const activeConsumer = consumers.some(
      (item) => ["running", "idle", "starting"].includes(item.status) && heartbeatFresh(item),
    );
    const health = q("#pipeline-health");
    health.textContent = sourceHub.reachable && activeConsumer ? "自动运行中" : sourceHub.reachable ? "等待消费者" : "采集服务未连接";
    health.classList.toggle("is-ready", sourceHub.reachable && activeConsumer);
    health.classList.toggle("is-error", !sourceHub.reachable);
    const metrics = q("#pipeline-metrics");
    clear(metrics);
    metrics.append(
      metricCard("规范化 JD", store.normalized_jds ?? 0, "按原始版本幂等保存"),
      metricCard("处理成功", statuses.processed ?? 0, "已 ACK"),
      metricCard("等待重试", statuses.retrying ?? 0, "暂不 ACK"),
      metricCard("死信", statuses.dead_letter ?? 0, "达到重试上限"),
    );
  }

  function sourceActionButton(source, action, label) {
    const button = element("button", {
      className: action === "disable" ? "tertiary-action action-auto" : "secondary-action action-auto",
      text: label,
      attrs: { type: "button" },
    });
    button.addEventListener("click", async () => {
      setBusy(button, true, action === "run" ? "排队中…" : "更新中…");
      try {
        await apiFetch(`${ROUTES.sourceRegistry}/${source.id}/${action}`, {
          method: "POST",
          reviewAuth: true,
          timeout: 15000,
        });
        announce(action === "run" ? `来源 ${source.source_name} 已加入采集队列。` : `来源 ${source.source_name} 状态已更新。`, "success");
        await loadPipeline();
      } catch (error) {
        announce(error.message, "error");
      } finally {
        setBusy(button, false);
      }
    });
    return button;
  }

  function renderSources(payload) {
    const container = q("#source-registry");
    clear(container);
    const sources = Array.isArray(payload?.items) ? payload.items : [];
    if (!sources.length) {
      appendText(container, "p", "没有已注册来源。请先运行 Source Hub 种子脚本。", "muted-copy");
      return;
    }
    for (const source of sources) {
      const card = element("article", { className: "source-card" });
      const top = element("div", { className: "source-card-top" });
      const title = element("div");
      appendText(title, "strong", source.display_name || source.source_name);
      appendText(title, "small", `${source.source_name} · ${source.adapter_name}`, "muted-copy");
      top.append(
        title,
        element("span", {
          className: `tag ${source.enabled ? "approved" : "draft"}`,
          text: source.enabled ? "已启用" : "已停用",
        }),
      );
      const meta = element("p", {
        className: "muted-copy source-meta",
        text: `健康：${source.health_status || "unknown"} · 上次成功：${formatDate(source.last_success_at)} · 间隔：${Math.round((source.crawl_interval_seconds || 0) / 3600)} 小时`,
      });
      const actions = element("div", { className: "inline-actions" });
      if (source.enabled) {
        actions.append(
          sourceActionButton(source, "run", "立即运行"),
          sourceActionButton(source, "disable", "停用"),
        );
      } else {
        actions.append(sourceActionButton(source, "enable", "启用"));
      }
      card.append(top, meta, actions);
      container.append(card);
    }
  }

  function renderNormalizedJds(payload) {
    const container = q("#normalized-jds-list");
    clear(container);
    const items = Array.isArray(payload?.items) ? payload.items : [];
    if (!items.length) {
      appendText(container, "p", "尚无自动清洗结果。启用来源后等待首个采集批次。", "muted-copy");
      return;
    }
    for (const item of items) {
      const record = item.record || {};
      const card = element("article", { className: "normalized-card" });
      appendText(card, "strong", record.standard_job_name || record.raw_job_title || "未命名岗位");
      appendText(card, "p", `${record.company || "未知企业"} · ${record.city || "地点未提供"} · ${item.source_name || "未知来源"}`, "muted-copy");
      const skills = Array.isArray(record.unique_skill_names) ? record.unique_skill_names.slice(0, 8) : [];
      if (skills.length) chipGroup(card, "技能", skills);
      const footer = element("div", { className: "source-card-top" });
      appendText(footer, "small", `清洗时间：${formatDate(item.updated_at)}`, "muted-copy");
      footer.append(
        element("span", {
          className: `tag ${record.review_priority ? "pending" : "verified"}`,
          text: record.review_priority ? `待复核 P${record.review_priority}` : "可用",
        }),
      );
      card.append(footer);
      container.append(card);
    }
  }

  function ingestionStatus(value) {
    return {
      retrying: "等待自动重试",
      dead_letter: "死信",
      rejected: "范围/质量拒绝",
    }[value] || value || "未知";
  }

  function reprocessEventButton(item) {
    const button = element("button", {
      className: "secondary-action action-auto",
      text: "重新清洗",
      attrs: { type: "button" },
    });
    button.addEventListener("click", async () => {
      setBusy(button, true, "排队中…");
      try {
        await apiFetch(ROUTES.reprocessSource, {
          method: "POST",
          json: { raw_job_version_id: item.raw_job_version_id },
          reviewAuth: true,
        });
        announce(`原始版本 ${item.raw_job_version_id} 已重新加入清洗队列。`, "success");
        await loadPipeline();
      } catch (error) {
        announce(error.message, "error");
      } finally {
        setBusy(button, false);
      }
    });
    return button;
  }

  function renderIngestionEvents(payload) {
    const container = q("#ingestion-events-list");
    clear(container);
    const items = Array.isArray(payload?.items) ? payload.items : [];
    if (!items.length) {
      appendText(container, "p", "当前没有等待重试、死信或范围拒绝事件。", "muted-copy");
      return;
    }
    for (const item of items) {
      const card = element("article", { className: "ingestion-card" });
      const top = element("div", { className: "source-card-top" });
      const title = element("div");
      appendText(title, "strong", item.source_name || "未知来源");
      appendText(title, "small", `原始版本：${item.raw_job_version_id || "未提供"}`, "muted-copy");
      top.append(
        title,
        element("span", {
          className: `tag ${item.status === "retrying" ? "pending" : "rejected"}`,
          text: ingestionStatus(item.status),
        }),
      );
      card.append(top);
      appendText(card, "p", `已尝试 ${item.attempt_count || 0} 次 · ${formatDate(item.updated_at)}`, "muted-copy");
      if (item.error_message) appendText(card, "p", item.error_message, "field-help");
      if (item.raw_job_version_id && item.status !== "retrying") {
        const actions = element("div", { className: "inline-actions" });
        actions.append(reprocessEventButton(item));
        card.append(actions);
      }
      container.append(card);
    }
  }

  async function loadPipeline() {
    const button = q("#refresh-pipeline");
    setBusy(button, true, "刷新中…");
    try {
      const [status, normalized, ingestionEvents] = await Promise.all([
        apiFetch(ROUTES.pipelineStatus),
        apiFetch(`${ROUTES.normalizedJds}?limit=20`),
        apiFetch(`${ROUTES.ingestionEvents}?problem_only=true&limit=20`),
      ]);
      renderPipelineStatus(status || {});
      renderNormalizedJds(normalized || {});
      renderIngestionEvents(ingestionEvents || {});
      try {
        renderSources(await apiFetch(`${ROUTES.sourceRegistry}?limit=100`));
      } catch (sourceError) {
        const container = q("#source-registry");
        showError(container, sourceError, "来源服务未连接");
      }
      state.pipelineLoaded = true;
      announce("数据管道状态已刷新。", "success");
    } catch (error) {
      q("#pipeline-health").textContent = "读取失败";
      q("#pipeline-health").classList.add("is-error");
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function readSkills(container) {
    const skills = [];
    for (const row of qa(".skill-row", container)) {
      const nameInput = q(".skill-name", row);
      const name = nameInput.value.trim();
      if (!name) continue;
      const confidenceInput = q(".skill-confidence", row);
      const confidence = Number(confidenceInput.value);
      if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) {
        confidenceInput.focus();
        throw new Error(`技能“${name}”的置信度必须在 0 到 1 之间。`);
      }
      const evidenceIds = q(".skill-evidence", row).value
        .split(/[,，]/)
        .map((item) => item.trim())
        .filter(Boolean);
      skills.push({
        skill: name,
        status: q(".skill-status", row).value,
        minimum_level: q(".skill-level", row).value,
        confidence,
        evidence_ids: evidenceIds,
      });
    }
    return skills;
  }

  function targetRoleFromForm() {
    const roleInput = q("#target-role-name");
    const roleName = roleInput.value.trim();
    if (!roleName) {
      roleInput.focus();
      throw new Error("请填写目标岗位名称。 ");
    }
    const required = readSkills(q("#required-skill-editor"));
    if (!required.length) {
      q("#add-required-skill").focus();
      throw new Error("目标岗位至少需要一项必备技能。 ");
    }
    if (!required.some((skill) => skill.status === "已验证")) {
      throw new Error("至少需要一项“已验证”的必备技能才能计算正式匹配分。 ");
    }
    const bonus = readSkills(q("#bonus-skill-editor"));
    const seenSkills = new Set();
    for (const skill of [...required, ...bonus]) {
      const key = skill.skill.toLocaleLowerCase("zh-CN").replace(/\s+/g, " ").trim();
      if (seenSkills.has(key)) throw new Error(`技能“${skill.skill}”重复出现，请合并后再提交。`);
      seenSkills.add(key);
    }
    const demoRoleName = state.demoTarget.role_name || state.demoTarget.job_name || "";
    const evidenceContext = roleName === demoRoleName ? state.demoTarget : {};
    const target = {
      ...evidenceContext,
      role_name: roleName,
      required_skills: required,
      bonus_skills: bonus,
    };
    delete target.job_name;
    const education = q("#target-education").value;
    const experience = q("#target-experience").value;
    if (education) target.minimum_education = education;
    else delete target.minimum_education;
    if (experience !== "") {
      const experienceYears = Number(experience);
      if (!Number.isFinite(experienceYears) || experienceYears < 0 || experienceYears > 60) {
        q("#target-experience").focus();
        throw new Error("最低经验年限必须在 0 到 60 年之间。 ");
      }
      target.minimum_experience_years = experienceYears;
    } else delete target.minimum_experience_years;
    state.targetRole = target;
    return target;
  }

  function statusTag(status) {
    const normalized = String(status || "unknown").toLowerCase();
    const labels = {
      pending: "待审核",
      draft: "草稿",
      approved: "已批准",
      rejected: "已驳回",
      builtin: "内置解析",
      enhanced: "增强解析",
      fallback: "已回退",
      verified: "已验证",
      "已验证": "已验证",
      "待审核": "待审核",
    };
    let cssStatus = normalized;
    if (["builtin", "enhanced", "verified", "已验证"].includes(normalized)) cssStatus = "verified";
    if (["fallback", "待审核"].includes(normalized)) cssStatus = "pending";
    return element("span", { className: `tag ${cssStatus}`, text: labels[normalized] || status || "未知" });
  }

  function metaItem(label, value) {
    const item = element("div", { className: "meta-item" });
    appendText(item, "span", label);
    appendText(item, "strong", value ?? "—");
    return item;
  }

  function chipGroup(container, title, values, kind = "") {
    const section = element("section", { className: "result-section" });
    appendText(section, "h3", title);
    const list = element("div", { className: "chip-list" });
    const items = Array.isArray(values) ? values : [];
    if (!items.length) {
      appendText(list, "span", "无", "muted-copy");
    } else {
      items.forEach((value) => list.append(element("span", { className: `chip ${kind}`.trim(), text: value })));
    }
    section.append(list);
    container.append(section);
  }

  function renderProfile(profile) {
    const container = q("#profile-result");
    clear(container);
    const header = element("div", { className: "result-header" });
    const title = element("div");
    appendText(title, "p", "RESUME PROFILE", "kicker");
    appendText(title, "h2", "简历解析画像");
    header.append(title, statusTag(profile.document_parser_status || profile.document_parser));
    container.append(header);

    const meta = element("div", { className: "meta-grid" });
    meta.append(
      metaItem("解析方式", `${profile.document_parser || "builtin"}${profile.document_parser_version ? ` ${profile.document_parser_version}` : ""}`),
      metaItem("文档类型", String(profile.source_type || "text").toUpperCase()),
      metaItem("学历识别", profile.education_level || "未识别"),
      metaItem("经验年限", profile.experience_years === null || profile.experience_years === undefined ? "未识别" : `${profile.experience_years} 年`),
      metaItem("解析置信度", percent(profile.parse_confidence)),
      metaItem("能力字典", profile.dictionary_version || "—"),
      metaItem("画像契约", profile.schema_version || "—"),
      metaItem("技能数量", Array.isArray(profile.skills) ? profile.skills.length : 0),
    );
    container.append(meta);

    const skills = (Array.isArray(profile.skills) ? profile.skills : []).map((skill) => {
      const name = typeof skill === "string" ? skill : skill.name || skill.skill || "未命名技能";
      if (typeof skill === "string") return name;
      return `${name} · ${skill.level || "unknown"} · ${percent(skill.confidence)}`;
    });
    chipGroup(container, "识别技能", skills);

    if (Array.isArray(profile.warnings) && profile.warnings.length) {
      const warningSection = element("section", { className: "result-section" });
      appendText(warningSection, "h3", "解析提醒");
      const warnings = element("ul", { className: "warning-list" });
      profile.warnings.forEach((warning) => warnings.append(element("li", { text: warning })));
      warningSection.append(warnings);
      container.append(warningSection);
    }
  }

  const DIMENSION_LABELS = Object.freeze({
    required_skills: "必备技能",
    bonus_skills: "加分技能",
    skill_level: "技能等级",
    education: "学历",
    experience: "经验年限",
  });

  function renderMatch(match) {
    const container = q("#match-result");
    clear(container);
    appendText(container, "p", "MATCH DIAGNOSIS", "kicker");
    appendText(container, "h2", match.role_name || "目标岗位");
    if (match.explanation) appendText(container, "p", match.explanation, "muted-copy");

    const score = clamp(match.score);
    const scoreLayout = element("div", { className: "score-layout" });
    const scoreRing = element("div", {
      className: "score-ring",
      attrs: {
        role: "progressbar",
        "aria-label": "综合匹配分",
        "aria-valuemin": 0,
        "aria-valuemax": 100,
        "aria-valuenow": score,
      },
    });
    scoreRing.style.setProperty("--score-value", String(score));
    appendText(scoreRing, "strong", Number(score.toFixed(1)));
    const decision = element("div", { className: "decision-copy" });
    appendText(decision, "strong", match.decision || "待判断");
    appendText(decision, "span", `结果置信度 ${percent(match.confidence)}`);
    scoreLayout.append(scoreRing, decision);
    container.append(scoreLayout);

    const scores = match.dimension_scores || {};
    const weights = match.dimension_weights || {};
    if (Object.keys(scores).length) {
      const section = element("section", { className: "result-section" });
      appendText(section, "h3", "分维度得分");
      const grid = element("div", { className: "dimension-grid" });
      Object.entries(scores).forEach(([name, value]) => {
        const dimension = element("div", { className: "dimension-card" });
        const label = element("div", { className: "dimension-label" });
        appendText(label, "span", DIMENSION_LABELS[name] || name);
        appendText(label, "strong", `${percent(value, false)} · 权重 ${percent(weights[name])}`);
        const track = element("div", { className: "bar-track", attrs: { "aria-hidden": "true" } });
        const fill = element("div", { className: "bar-fill" });
        fill.style.setProperty("--bar-value", `${clamp(value)}%`);
        track.append(fill);
        dimension.append(label, track);
        grid.append(dimension);
      });
      section.append(grid);
      container.append(section);
    }

    chipGroup(container, "已匹配必备技能", match.matched_required_skills);
    chipGroup(container, "已匹配加分技能", match.matched_bonus_skills);
    chipGroup(container, "待补能力", match.missing_required_skills, "missing");
    chipGroup(container, "未计分的待核验能力", match.excluded_pending_skills, "pending");

    const otherGaps = [];
    for (const gap of Array.isArray(match.level_gaps) ? match.level_gaps : []) {
      otherGaps.push(`${gap.skill || "技能"}：${gap.current || "unknown"} → ${gap.required || "unknown"}`);
    }
    if (match.education_gap) otherGaps.push(match.education_gap);
    if (match.experience_gap !== null && match.experience_gap !== undefined) otherGaps.push(`相关经验仍差 ${match.experience_gap} 年`);
    if (otherGaps.length) chipGroup(container, "其他差距", otherGaps, "missing");

    const evidenceIds = Array.isArray(match.target_evidence_ids) ? match.target_evidence_ids : [];
    chipGroup(container, "岗位评分证据 ID", evidenceIds);
  }

  function renderLearningPath(path) {
    const container = q("#learning-result");
    clear(container);
    appendText(container, "p", "LEARNING PATH", "kicker");
    appendText(container, "h2", "个性化学习路径");
    if (path.note) appendText(container, "p", path.note, "muted-copy");
    const steps = Array.isArray(path.steps) ? path.steps : [];
    if (!steps.length) {
      const notice = element("div", { className: "notice-box", text: "当前没有需要补齐的必备技能。" });
      container.append(notice);
      return;
    }
    const list = element("ol", { className: "learning-list" });
    steps.forEach((step) => {
      const item = element("li");
      const copy = element("div", { className: "learning-step-copy" });
      appendText(copy, "strong", `${step.skill || "学习任务"} · ${step.phase || "核心技能"}`);
      if (Array.isArray(step.prerequisites) && step.prerequisites.length) {
        appendText(copy, "span", `前置：${step.prerequisites.join("、")}`);
      }
      if (step.objective) appendText(copy, "span", `目标：${step.objective}`);
      if (step.acceptance_criteria) appendText(copy, "small", `验收：${step.acceptance_criteria}`);
      if (step.reason) appendText(copy, "small", `原因：${step.reason}`);
      item.append(copy);
      list.append(item);
    });
    container.append(list);
    if (Array.isArray(path.evidence_ids) && path.evidence_ids.length) {
      chipGroup(container, "路径依据", path.evidence_ids);
    }
  }

  async function runDiagnosis(event) {
    event.preventDefault();
    const button = q("#run-diagnosis");
    const results = q("#diagnosis-results");
    state.resumeProfile = null;
    state.match = null;
    state.learningPath = null;
    results.hidden = true;
    ["#profile-result", "#match-result", "#learning-result"].forEach((selector) => clear(q(selector)));
    setBusy(button, true, "正在生成诊断…");
    announce("正在解析简历，请稍候。", "info");
    try {
      const targetRole = targetRoleFromForm();
      const file = q("#resume-file").files[0];
      const resumeText = q("#resume-text").value.trim();
      if (file && file.size > 10 * 1024 * 1024) {
        q("#resume-file").focus();
        throw new Error("简历文件不能超过 10 MB。 ");
      }
      if (!file && resumeText.length < 3) {
        q("#resume-text").focus();
        throw new Error("请粘贴至少 3 个字符的简历文本，或选择一个简历文件。 ");
      }

      let profile;
      if (file) {
        const form = new FormData();
        form.append("file", file);
        profile = await apiFetch(ROUTES.parseUpload, { method: "POST", form, timeout: 140000 });
      } else {
        profile = await apiFetch(ROUTES.parseText, { method: "POST", json: { text: resumeText } });
      }
      state.resumeProfile = profile;
      results.hidden = false;
      renderProfile(profile);
      announce("简历画像已生成，正在计算人岗匹配。", "info");

      const diagnosis = await apiFetch(ROUTES.diagnose, {
        method: "POST",
        json: { resume_profile: profile, target_role: targetRole },
      });
      const match = diagnosis?.match || diagnosis?.match_result || diagnosis;
      state.match = match;
      renderMatch(match);

      const knownSkills = (Array.isArray(profile.skills) ? profile.skills : [])
        .map((skill) => typeof skill === "string" ? skill : skill.name || skill.skill)
        .filter(Boolean);
      let learningPath;
      try {
        const pathResponse = await apiFetch(ROUTES.learningPath, {
          method: "POST",
          json: { match_result: match, known_skills: knownSkills },
        });
        learningPath = pathResponse?.learning_path || pathResponse;
      } catch (pathError) {
        if (diagnosis?.learning_path) {
          learningPath = diagnosis.learning_path;
          announce(`独立学习路径接口不可用，已使用诊断结果内的路径：${pathError.message}`, "error");
        } else {
          throw pathError;
        }
      }
      state.learningPath = learningPath;
      renderLearningPath(learningPath);
      announce("人岗诊断与学习路径已生成。", "success");
      focusHeading(results);
    } catch (error) {
      results.hidden = false;
      if (!state.resumeProfile) showError(q("#profile-result"), error, "简历解析失败");
      else if (!state.match) showError(q("#match-result"), error, "匹配诊断失败");
      else showError(q("#learning-result"), error, "学习路径生成失败");
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function renderTrust(assessment) {
    const container = q("#trust-result");
    clear(container);
    container.classList.add("has-result");
    appendText(container, "p", "TRUST ASSESSMENT", "kicker");
    appendText(container, "h2", "多源证据可信度");
    appendText(container, "strong", percent(assessment.overall_score), "trust-score");
    const metrics = element("div", { className: "trust-metric-grid" });
    const values = [
      ["记录数量", assessment.record_count],
      ["独立内容", assessment.unique_content_count],
      ["数据完整性", percent(assessment.completeness)],
      ["数据时效性", percent(assessment.recency)],
      ["来源多样性", percent(assessment.source_diversity)],
      ["跨源印证", percent(assessment.cross_source_corroboration)],
      ["重复独立性", percent(assessment.duplicate_independence)],
      ["来源 / 企业", `${assessment.source_count ?? "—"} / ${assessment.company_count ?? "—"}`],
    ];
    values.forEach(([label, value]) => {
      const item = element("div", { className: "trust-metric" });
      appendText(item, "span", label);
      appendText(item, "strong", value ?? "—");
      metrics.append(item);
    });
    container.append(metrics);
    if (Array.isArray(assessment.flags) && assessment.flags.length) {
      const warnings = element("ul", { className: "warning-list" });
      assessment.flags.forEach((flag) => warnings.append(element("li", { text: flag })));
      container.append(warnings);
    } else {
      container.append(element("div", { className: "notice-box", text: "当前未发现需要特别提示的可信度风险。" }));
    }
  }

  async function assessTrust(event) {
    event.preventDefault();
    const button = q("#assess-trust");
    setBusy(button, true, "评估中…");
    try {
      const records = parseJsonInput(q("#trust-records"), "array", "证据记录");
      if (!records.length) throw new Error("请至少提供一条证据记录。 ");
      const assessment = await apiFetch(ROUTES.trust, { method: "POST", json: { records } });
      renderTrust(assessment);
      announce("证据可信度评估已完成。", "success");
      focusHeading(q("#trust-result"));
    } catch (error) {
      showError(q("#trust-result"), error, "可信度评估失败");
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function graphPayload(value) {
    if (!value || typeof value !== "object") return { nodes: [], relationships: [] };
    return value.graph_payload || value.graph || value;
  }

  function nodeIdentity(node) {
    return String(node?.key || node?.id || node?.node_id || "");
  }

  function nodeName(node) {
    const properties = node?.properties || {};
    return properties.name || properties.text || node?.name || node?.title || nodeIdentity(node) || "未命名节点";
  }

  function relationEndpointName(reference, lookup) {
    if (reference && typeof reference === "object") {
      if (reference.name || reference.properties?.name) return reference.name || reference.properties.name;
      const key = reference.key || reference.id || reference.node_id;
      if (key && lookup.has(String(key))) return lookup.get(String(key));
      return key || reference.label || "未知节点";
    }
    const key = String(reference ?? "");
    return lookup.get(key) || key || "未知节点";
  }

  function graphView(value, title = "岗位能力关系预览", kicker = "GRAPH PREVIEW") {
    const graph = graphPayload(value);
    const nodes = Array.isArray(graph.nodes) ? graph.nodes : [];
    const relationships = Array.isArray(graph.relationships)
      ? graph.relationships
      : Array.isArray(graph.edges) ? graph.edges : [];
    const wrapper = element("div");
    const heading = element("div", { className: "graph-summary" });
    const copy = element("div");
    appendText(copy, "p", kicker, "kicker");
    appendText(copy, "h2", title);
    const counts = element("div", { className: "graph-counts" });
    counts.append(
      element("span", { className: "tag verified", text: `${nodes.length} 个节点` }),
      element("span", { className: "tag candidate", text: `${relationships.length} 条关系` }),
    );
    heading.append(copy, counts);
    wrapper.append(heading);

    if (!nodes.length) {
      wrapper.append(element("div", { className: "notice-box", text: "当前预览没有可展示的节点。" }));
      return wrapper;
    }

    const lookup = new Map();
    nodes.forEach((node) => {
      const key = nodeIdentity(node);
      if (key) lookup.set(key, nodeName(node));
    });
    const canvas = element("div", { className: "graph-canvas", attrs: { "aria-label": "图谱节点列表" } });
    nodes.forEach((node) => {
      const label = String(node.label || node.type || "Node");
      const card = element("article", { className: `graph-node ${label.toLowerCase()}` });
      appendText(card, "span", label, "node-label");
      appendText(card, "strong", nodeName(node));
      const status = node.properties?.status || node.status;
      if (status) appendText(card, "small", `状态：${status}`);
      const key = nodeIdentity(node);
      if (key) appendText(card, "small", `ID：${key}`);
      canvas.append(card);
    });
    wrapper.append(canvas);

    const relationSection = element("section", { className: "result-section" });
    appendText(relationSection, "h3", "关系列表");
    const relationList = element("ul", { className: "relation-list" });
    if (!relationships.length) {
      relationList.append(element("li", { className: "muted-copy", text: "当前没有关系。" }));
    }
    relationships.forEach((relationship) => {
      const type = String(relationship.type || relationship.relation || relationship.label || "RELATED_TO");
      const status = relationship.properties?.status || relationship.status || "";
      const candidate = type.startsWith("CANDIDATE_") || ["待审核", "pending", "candidate"].includes(String(status).toLowerCase());
      const item = element("li", { className: `relation-item${candidate ? " candidate" : ""}` });
      appendText(item, "span", relationEndpointName(relationship.from ?? relationship.source, lookup));
      const arrow = element("span", { className: "relation-arrow", attrs: { "aria-label": `关系 ${type}` } });
      arrow.append(document.createTextNode("→"), element("small", { text: type }));
      appendText(item, "span", relationEndpointName(relationship.to ?? relationship.target, lookup));
      item.insertBefore(arrow, item.children[1]);
      if (candidate) item.setAttribute("aria-label", "待审核候选关系");
      relationList.append(item);
    });
    relationSection.append(relationList);
    wrapper.append(relationSection);
    return wrapper;
  }

  function renderGraph(value) {
    const container = q("#graph-result");
    clear(container);
    container.classList.add("has-result");
    container.append(graphView(value));
  }

  async function previewGraph(event) {
    event.preventDefault();
    const button = q("#preview-graph");
    setBusy(button, true, "生成中…");
    try {
      const source = q('input[name="graph-source"]:checked').value;
      let route;
      let body;
      if (source === "normalized-jds") {
        route = ROUTES.graphNormalizedJds;
        body = { records: parseJsonInput(q("#normalized-jds-input"), "array", "标准化 JD") };
      } else if (source === "ability-changes") {
        route = ROUTES.graphAbilityChanges;
        body = { changes: parseJsonInput(q("#ability-changes-input"), "array", "能力变化") };
      } else {
        route = ROUTES.graph;
        body = { job_definition: targetRoleFromForm() };
      }
      const graph = await apiFetch(route, { method: "POST", json: body });
      renderGraph(graph);
      announce("图谱预览已生成；虚线候选关系仍需人工审核。", "success");
      focusHeading(q("#graph-result"));
    } catch (error) {
      showError(q("#graph-result"), error, "图谱预览失败");
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function svgElement(tagName, attributes = {}) {
    const item = document.createElementNS("http://www.w3.org/2000/svg", tagName);
    Object.entries(attributes).forEach(([name, value]) => item.setAttribute(name, String(value)));
    return item;
  }

  function endpointKey(reference) {
    if (reference && typeof reference === "object") {
      return String(reference.key || reference.id || reference.node_id || "");
    }
    return String(reference || "");
  }

  function nodeTechnologyStack(node) {
    const properties = node?.properties || {};
    return firstString(properties.technology_stack, properties.layer, properties.category);
  }

  function populatePanoramaFilters(graph) {
    const select = q("#panorama-stack-filter");
    const current = select.value;
    const stacks = [...new Set(
      (graph.nodes || []).map(nodeTechnologyStack).filter(Boolean),
    )].sort((left, right) => left.localeCompare(right, "zh-CN"));
    clear(select);
    select.append(element("option", { text: "全部技术栈", attrs: { value: "" } }));
    stacks.forEach((stack) => select.append(element("option", { text: stack, attrs: { value: stack } })));
    if (stacks.includes(current)) select.value = current;
  }

  function inspectPanoramaNode(node, relationships) {
    const inspector = q("#panorama-inspector");
    clear(inspector);
    appendText(inspector, "p", "NODE DETAIL", "kicker");
    appendText(inspector, "h3", nodeName(node));
    const properties = node.properties || {};
    const connected = relationships.filter((relation) => (
      endpointKey(relation.from ?? relation.source) === nodeIdentity(node)
      || endpointKey(relation.to ?? relation.target) === nodeIdentity(node)
    ));
    const facts = element("dl");
    const rows = [
      ["类型", node.label || node.type || "Node"],
      ["技术栈", nodeTechnologyStack(node) || "未标注"],
      ["稳定 ID", nodeIdentity(node)],
      ["关联关系", connected.length],
      ["字典版本", properties.dictionary_version || "—"],
    ];
    rows.forEach(([label, value]) => {
      facts.append(element("dt", { text: label }), element("dd", { text: value || "—" }));
    });
    inspector.append(facts);
    const types = [...new Set(connected.map((relation) => relation.type).filter(Boolean))];
    if (types.length) chipGroup(inspector, "关系类型", types);
  }

  function renderPanoramaGraph(graphValue) {
    const graph = graphPayload(graphValue);
    const allNodes = Array.isArray(graph.nodes) ? graph.nodes : [];
    const allRelationships = Array.isArray(graph.relationships) ? graph.relationships : [];
    const svg = q("#panorama-graph");
    clear(svg);
    if (!allNodes.length) {
      q("#panorama-summary").textContent = "当前没有已发布或可预览的图谱数据。";
      return;
    }

    const stack = q("#panorama-stack-filter").value;
    const level = q("#panorama-level-filter").value;
    const search = q("#panorama-search").value.trim().toLocaleLowerCase("zh-CN");
    const allowedLabels = new Set(["Position", "Skill", "Responsibility", "Scenario"]);
    const levelsByNode = new Map();
    allRelationships.forEach((relation) => {
      const relationLevel = String(relation.properties?.skill_level || "unknown");
      [endpointKey(relation.from ?? relation.source), endpointKey(relation.to ?? relation.target)]
        .filter(Boolean)
        .forEach((key) => {
          if (!levelsByNode.has(key)) levelsByNode.set(key, new Set());
          levelsByNode.get(key).add(relationLevel);
        });
    });

    let nodes = allNodes.filter((node) => allowedLabels.has(String(node.label || node.type)));
    nodes = nodes.filter((node) => {
      const label = String(node.label || node.type);
      if (label === "Skill" && stack && nodeTechnologyStack(node) !== stack) return false;
      if (label === "Skill" && level) {
        const nodeLevels = levelsByNode.get(nodeIdentity(node)) || new Set(["unknown"]);
        if (!nodeLevels.has(level)) return false;
      }
      if (search && !nodeName(node).toLocaleLowerCase("zh-CN").includes(search)) return false;
      return true;
    });

    if (!search) {
      const positions = allNodes.filter((node) => String(node.label || node.type) === "Position");
      const existing = new Set(nodes.map(nodeIdentity));
      positions.forEach((node) => {
        if (!existing.has(nodeIdentity(node))) nodes.unshift(node);
      });
    }
    nodes = nodes.slice(0, 42);
    const visibleKeys = new Set(nodes.map(nodeIdentity));
    const relationships = allRelationships.filter((relation) => (
      visibleKeys.has(endpointKey(relation.from ?? relation.source))
      && visibleKeys.has(endpointKey(relation.to ?? relation.target))
    ));

    const groups = {
      Position: nodes.filter((node) => String(node.label || node.type) === "Position"),
      Skill: nodes.filter((node) => String(node.label || node.type) === "Skill"),
      Other: nodes.filter((node) => !["Position", "Skill"].includes(String(node.label || node.type))),
    };
    const coordinates = new Map();
    groups.Position.forEach((node, index) => {
      coordinates.set(nodeIdentity(node), { x: 120, y: 120 + index * Math.min(95, 430 / Math.max(groups.Position.length, 1)) });
    });
    groups.Skill.forEach((node, index) => {
      const angle = (Math.PI * 2 * index) / Math.max(groups.Skill.length, 1) - Math.PI / 2;
      const ring = 205 + (index % 3) * 26;
      coordinates.set(nodeIdentity(node), { x: 530 + Math.cos(angle) * ring, y: 310 + Math.sin(angle) * ring });
    });
    groups.Other.forEach((node, index) => {
      coordinates.set(nodeIdentity(node), { x: 880, y: 100 + index * Math.min(82, 450 / Math.max(groups.Other.length, 1)) });
    });

    relationships.forEach((relation) => {
      const source = coordinates.get(endpointKey(relation.from ?? relation.source));
      const target = coordinates.get(endpointKey(relation.to ?? relation.target));
      if (!source || !target) return;
      const candidate = String(relation.type || "").startsWith("CANDIDATE_");
      svg.append(svgElement("line", {
        x1: source.x,
        y1: source.y,
        x2: target.x,
        y2: target.y,
        class: `graph-edge${candidate ? " candidate" : ""}`,
      }));
    });

    nodes.forEach((node) => {
      const point = coordinates.get(nodeIdentity(node));
      if (!point) return;
      const label = String(node.label || node.type || "Node").toLowerCase();
      const group = svgElement("g", {
        class: `network-node ${label}`,
        transform: `translate(${point.x} ${point.y})`,
        tabindex: "0",
        role: "button",
        "aria-label": `${node.label || "节点"}：${nodeName(node)}`,
      });
      group.append(svgElement("circle", { r: label === "position" ? 13 : 10 }));
      const textNode = svgElement("text", { x: 16, y: 4 });
      const displayName = nodeName(node);
      textNode.textContent = displayName.length > 15 ? `${displayName.slice(0, 14)}…` : displayName;
      group.append(textNode);
      const inspect = () => inspectPanoramaNode(node, relationships);
      group.addEventListener("click", inspect);
      group.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          inspect();
        }
      });
      svg.append(group);
    });
    q("#panorama-summary").textContent = (
      `当前显示 ${nodes.length}/${allNodes.length} 个节点、${relationships.length}/${allRelationships.length} 条关系。`
      + (nodes.length >= 42 ? "为保持交互流畅，本视图最多展示 42 个筛选结果。" : "")
    );
  }

  function renderClosedLoop(result) {
    state.closedLoop = result;
    state.panoramaGraph = result.graph;
    q("#closed-loop-results").hidden = false;
    q("#closed-loop-status").textContent = `完成 · ${Math.round(Number(result.elapsed_ms) || 0)} ms`;
    const layers = Array.isArray(result.layers) ? result.layers : [];
    qa("#closed-loop-progress li").forEach((item, index) => {
      const layer = layers[index] || {};
      item.className = String(layer.status || "").replaceAll("_", "-");
      const detail = Object.entries(layer.metrics || {})
        .slice(0, 2)
        .map(([key, value]) => `${key.replaceAll("_", " ")} ${typeof value === "object" ? "" : value}`)
        .join(" · ");
      q("small", item).textContent = detail || layer.status || "完成";
    });

    const sourceLayer = layers[0]?.metrics || {};
    const cleanLayer = layers[1]?.metrics || {};
    const evolveLayer = layers[3]?.metrics || {};
    const graphLayer = layers[4]?.metrics || {};
    const matchLayer = layers[5]?.metrics || {};
    const metrics = q("#closed-loop-metrics");
    clear(metrics);
    metrics.append(
      metricCard("多源 JD", sourceLayer.input_count, `${sourceLayer.source_count || 0} 个来源`),
      metricCard("清洗通过", cleanLayer.accepted_count, `可信度 ${percent(cleanLayer.trust_score)}`),
      metricCard("发现 / 演化", `${evolveLayer.candidate_count || 0} / ${evolveLayer.ability_change_count || 0}`, "候选岗位 / 能力变化"),
      metricCard("图谱规模", `${graphLayer.node_count || 0} / ${graphLayer.relationship_count || 0}`, "节点 / 关系"),
      metricCard("人岗匹配", percent(matchLayer.match_score, false), "多维加权得分"),
    );

    const definition = result.discovery?.job_definition || {};
    const candidate = result.discovery?.selected_candidate || {};
    const newJob = q("#new-job-result");
    clear(newJob);
    appendText(newJob, "p", "NEW ROLE CANDIDATE", "kicker");
    appendText(newJob, "h2", definition.role_name || candidate.tentative_name || "待审核新岗位");
    appendText(newJob, "p", candidate.classification_reason || "该候选由能力簇与既有岗位基线比较产生。", "muted-copy");
    const facts = element("ul", { className: "result-facts" });
    facts.append(
      element("li", { text: `判定：${candidate.classification || "待人工审核"}` }),
      element("li", { text: `综合得分：${percent(candidate.overall_score)}` }),
      element("li", { text: `证据 JD：${definition.evidence_summary?.retrieved_jd_count || 0} 条` }),
    );
    newJob.append(facts);
    chipGroup(newJob, "必备技能", (definition.required_skills || []).map((item) => item.skill || item));
    chipGroup(newJob, "加分技能", (definition.bonus_skills || []).map((item) => item.skill || item));
    chipGroup(newJob, "典型场景", (definition.typical_scenarios || []).map((item) => item.name || item.text || item));
    const reviewButton = element("button", { className: "secondary-action action-auto", text: "进入人工审核", attrs: { type: "button" } });
    reviewButton.addEventListener("click", () => {
      state.reviewsLoaded = false;
      switchTab("tab-review");
      loadReviews();
    });
    newJob.append(reviewButton);

    const evolution = q("#evolution-result");
    clear(evolution);
    appendText(evolution, "p", "ABILITY EVOLUTION", "kicker");
    appendText(evolution, "h2", "Java开发工程师 · 2025 → 2026");
    appendText(evolution, "p", "新增、删除和持续能力均绑定代表性 JD，结论先进入人工复核。", "muted-copy");
    const changeList = element("ul", { className: "change-list" });
    const changes = [...(result.evolution?.changes || [])]
      .sort((left, right) => Number(right.change_strength || 0) - Number(left.change_strength || 0))
      .slice(0, 12);
    changes.forEach((change) => {
      const item = element("li", { className: "change-item" });
      appendText(item, "strong", change.item_name || "未命名能力");
      item.append(element("span", { className: `tag ${change.change_type === "持续核心" ? "verified" : "candidate"}`, text: change.change_type }));
      appendText(item, "small", `频率 ${percent(change.baseline_frequency)} → ${percent(change.current_frequency)} · 证据 ${(change.representative_jd_ids || []).length} 条`);
      changeList.append(item);
    });
    if (!changes.length) changeList.append(element("li", { text: "样本窗口不足，当前不输出强变化结论。" }));
    evolution.append(changeList);

    populatePanoramaFilters(result.graph || {});
    renderPanoramaGraph(result.graph || {});
  }

  async function runClosedLoop() {
    const button = q("#run-closed-loop");
    setBusy(button, true, "七层运行中…");
    q("#closed-loop-status").textContent = "运行中";
    announce("正在执行七层闭环并生成待审核项。", "info");
    try {
      const result = await apiFetch(ROUTES.closedLoop, {
        method: "POST",
        json: { use_demo_data: true },
        timeout: 60000,
      });
      renderClosedLoop(result);
      state.reviewsLoaded = false;
      announce("七层闭环已完成；新岗位定义和能力变化已进入人工审核。", "success");
      focusHeading(q("#closed-loop-results"));
    } catch (error) {
      q("#closed-loop-status").textContent = "运行失败";
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  async function loadPublishedGraph() {
    const button = q("#load-published-graph");
    setBusy(button, true, "读取中…");
    try {
      const result = await apiFetch(ROUTES.graphExplore);
      const published = result.published_graph || {};
      const graph = (published.nodes || []).length ? published : result.latest_preview_graph;
      state.panoramaGraph = graph || { nodes: [], relationships: [] };
      populatePanoramaFilters(state.panoramaGraph);
      renderPanoramaGraph(state.panoramaGraph);
      announce(
        (published.nodes || []).length ? "已加载人工批准后的发布图谱。" : "尚无已发布内容，已加载最近一次闭环预览。",
        "success",
      );
    } catch (error) {
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function reviewStatusLabel(status) {
    return { pending: "待审核", draft: "草稿", approved: "已批准", rejected: "已驳回" }[status] || status || "未知";
  }

  function reviewTitle(item) {
    const payload = item?.payload || {};
    if (item?.item_type === "ability_change") {
      const changes = Array.isArray(payload.changes) ? payload.changes : [payload];
      const first = changes[0] || {};
      const abilityTitle = [first.standard_job_name, first.item_name, first.change_type]
        .filter(Boolean)
        .join(" · ");
      if (abilityTitle) return abilityTitle;
    }
    return payload.role_name || payload.job_name || payload.skill || payload.name || item?.item_id || "未命名审核项";
  }

  function reviewUrl(itemId, suffix = "") {
    return `${ROUTES.reviews}/${encodeURIComponent(itemId)}${suffix}`;
  }

  function renderReviewList(items) {
    const container = q("#review-list");
    clear(container);
    const reviews = Array.isArray(items) ? items : [];
    if (!reviews.length) {
      container.append(element("p", { className: "muted-copy", text: "当前筛选条件下没有审核记录。" }));
      return;
    }
    reviews.forEach((item) => {
      const card = element("button", {
        className: "review-card",
        attrs: {
          type: "button",
          "data-review-id": item.item_id,
          "aria-current": state.selectedReview?.item_id === item.item_id ? "true" : "false",
        },
      });
      const top = element("span", { className: "review-card-top" });
      appendText(top, "strong", reviewTitle(item));
      top.append(statusTag(item.status));
      const bottom = element("span", { className: "review-card-bottom" });
      appendText(bottom, "span", item.item_type === "ability_change" ? "能力变化" : "岗位定义");
      appendText(bottom, "span", `v${item.version || 1} · ${formatDate(item.updated_at)}`);
      card.append(top, bottom);
      card.addEventListener("click", () => selectReview(item.item_id));
      container.append(card);
    });
  }

  async function loadReviews() {
    const container = q("#review-list");
    container.setAttribute("aria-busy", "true");
    try {
      const parameters = new URLSearchParams();
      const type = q("#review-filter-type").value;
      const status = q("#review-filter-status").value;
      if (type) parameters.set("item_type", type);
      if (status) parameters.set("status", status);
      parameters.set("limit", "100");
      const items = await apiFetch(`${ROUTES.reviews}?${parameters}`, { reviewAuth: true });
      renderReviewList(items);
      state.reviewsLoaded = true;
      announce(`审核队列已加载，共 ${Array.isArray(items) ? items.length : 0} 条。`, "success");
    } catch (error) {
      showError(container, error, "审核队列加载失败");
      announce(error.message, "error");
    } finally {
      container.removeAttribute("aria-busy");
    }
  }

  function auditTimeline(audit) {
    const section = element("section", { className: "result-section" });
    appendText(section, "h3", "审计时间线");
    const list = element("ol", { className: "audit-list" });
    const entries = Array.isArray(audit) ? audit : [];
    if (!entries.length) list.append(element("li", { className: "muted-copy", text: "暂无审计记录。" }));
    entries.forEach((entry) => {
      const item = element("li");
      const transition = `${entry.from_status ? reviewStatusLabel(entry.from_status) : "创建"} → ${reviewStatusLabel(entry.to_status)}`;
      appendText(item, "strong", `${transition} · v${entry.to_version ?? "—"}`);
      if (entry.reviewer_note) appendText(item, "span", entry.reviewer_note);
      appendText(item, "small", formatDate(entry.created_at));
      list.append(item);
    });
    section.append(list);
    return section;
  }

  function publicationSection(preview, item = null) {
    const section = element("section", { className: "publication-preview" });
    if (!preview) {
      appendText(section, "h3", "发布预览");
      section.append(element("div", { className: "notice-box", text: "批准后可查看将进入正式图谱的节点和关系。" }));
      return section;
    }
    const graph = preview.graph_payload || preview;
    section.append(graphView(graph, "批准后的发布预览", "PUBLICATION PREVIEW"));
    if (preview.notice) section.append(element("div", { className: "notice-box", text: preview.notice }));
    if (preview.formal_relationship_count !== undefined || preview.candidate_relationship_count !== undefined) {
      const summary = element("div", { className: "chip-list" });
      summary.append(
        element("span", { className: "chip", text: `正式关系 ${preview.formal_relationship_count ?? 0}` }),
        element("span", { className: "chip pending", text: `候选关系 ${preview.candidate_relationship_count ?? 0}` }),
      );
      section.append(summary);
    }
    if (preview.publication_status || preview.external_publish_eligible !== undefined) {
      const eligibility = preview.external_publish_eligible === true
        ? "已通过发布门禁，可写入本地可审计图谱；full profile 同步写入 Neo4j。"
        : preview.external_publish_eligible === false
          ? "尚未通过外部发布门禁，请先处理候选关系或证据缺口。"
          : "";
      const status = preview.publication_status ? `发布状态：${preview.publication_status}。` : "";
      section.prepend(element("div", { className: "notice-box", text: `${status}${eligibility}` }));
    }
    if (Array.isArray(preview.publication_blockers) && preview.publication_blockers.length) {
      const blockerSection = element("section", { className: "result-section" });
      appendText(blockerSection, "h3", "发布阻断项");
      const blockers = element("ul", { className: "warning-list" });
      preview.publication_blockers.forEach((blocker) => blockers.append(element("li", { text: blocker })));
      blockerSection.append(blockers);
      section.append(blockerSection);
    }
    if (item?.status === "approved" && preview.external_publish_eligible === true) {
      const publish = element("button", {
        className: "primary-action publish-action",
        text: "发布到岗位能力知识图谱",
        attrs: { type: "button" },
      });
      publish.addEventListener("click", () => publishReview(item, publish));
      section.append(publish);
    }
    return section;
  }

  function renderReviewDetail(item, audit, preview = null) {
    const container = q("#review-detail");
    clear(container);
    container.classList.add("has-result");
    const meta = element("div", { className: "review-meta" });
    const copy = element("div");
    appendText(copy, "p", "REVIEW DETAIL", "kicker");
    appendText(copy, "h2", reviewTitle(item));
    appendText(copy, "p", `${item.item_type === "ability_change" ? "能力变化" : "岗位定义"} · 版本 ${item.version || 1} · 更新于 ${formatDate(item.updated_at)}`, "muted-copy");
    meta.append(copy, statusTag(item.status));
    container.append(meta);

    const payloadSection = element("section", { className: "result-section" });
    appendText(payloadSection, "h3", "待审内容");
    payloadSection.append(element("pre", { className: "review-payload", text: stringify(item.payload || {}) }));
    container.append(payloadSection);
    if (item.reviewer_note) {
      container.append(element("div", { className: "notice-box", text: `当前审核说明：${item.reviewer_note}` }));
    }

    if (item.status === "pending") {
      const form = element("form", { className: "review-decision-form" });
      const label = element("label", { text: "审核说明（批准或驳回前必填）" });
      label.setAttribute("for", "review-decision-note");
      const note = element("textarea", {
        attrs: {
          id: "review-decision-note",
          rows: 4,
          maxlength: 2000,
          required: "",
          placeholder: "说明证据复核结论和决定理由。",
        },
      });
      note.value = item.reviewer_note || "";
      const actions = element("div", { className: "decision-actions" });
      const approve = element("button", { className: "primary-action approve-action", text: "批准并查看发布预览", attrs: { type: "button" } });
      const reject = element("button", { className: "primary-action reject-action", text: "驳回", attrs: { type: "button" } });
      approve.addEventListener("click", () => decideReview(item, "approved", note, approve));
      reject.addEventListener("click", () => decideReview(item, "rejected", note, reject));
      actions.append(approve, reject);
      form.append(label, note, actions);
      container.append(form);
    } else {
      const form = element("form", { className: "review-decision-form" });
      const label = element("label", { text: "重新进入待审核的说明" });
      label.setAttribute("for", "review-reopen-note");
      const note = element("textarea", {
        attrs: {
          id: "review-reopen-note",
          rows: 3,
          maxlength: 2000,
          required: "",
          placeholder: "说明为何需要提交或重新复核。",
        },
      });
      const reopen = element("button", {
        className: "secondary-action",
        text: item.status === "draft" ? "提交审核" : "重新进入待审核",
        attrs: { type: "button" },
      });
      reopen.addEventListener("click", () => decideReview(item, "pending", note, reopen));
      form.append(label, note, reopen);
      container.append(
        element("div", {
          className: "notice-box",
          text: `该记录当前为${reviewStatusLabel(item.status)}；状态变化会生成新版本并写入审计时间线。`,
        }),
        form,
      );
    }

    container.append(auditTimeline(audit), publicationSection(preview, item));
  }

  async function publishReview(item, button) {
    setBusy(button, true, "发布中…");
    try {
      const result = await apiFetch(reviewUrl(item.item_id, "/publish"), {
        method: "POST",
        reviewAuth: true,
        timeout: 30000,
      });
      state.panoramaGraph = result.local_publication?.graph_payload || result.graph_payload;
      announce(
        result.neo4j_status === "imported"
          ? "图谱已写入本地存储并同步至 Neo4j。"
          : "图谱已写入本地可审计存储。",
        "success",
      );
      await selectReview(item.item_id);
    } catch (error) {
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  async function selectReview(itemId) {
    const container = q("#review-detail");
    container.setAttribute("aria-busy", "true");
    qa(".review-card", q("#review-list")).forEach((card) => card.setAttribute("aria-current", String(card.dataset.reviewId === itemId)));
    try {
      const [item, audit] = await Promise.all([
        apiFetch(reviewUrl(itemId), { reviewAuth: true }),
        apiFetch(reviewUrl(itemId, "/audit"), { reviewAuth: true }),
      ]);
      state.selectedReview = item;
      let preview = null;
      if (item.status === "approved") {
        try {
          preview = await apiFetch(reviewUrl(itemId, "/publication-preview"), { reviewAuth: true });
        } catch (previewError) {
          preview = { graph_payload: { nodes: [], relationships: [] }, publication_status: `预览失败：${previewError.message}` };
        }
      }
      renderReviewDetail(item, audit, preview);
      announce(`已打开审核记录 ${itemId}。`, "success");
      focusHeading(container);
    } catch (error) {
      showError(container, error, "审核详情加载失败");
      announce(error.message, "error");
    } finally {
      container.removeAttribute("aria-busy");
    }
  }

  async function decideReview(item, status, noteInput, button) {
    const reviewerNote = noteInput.value.trim();
    if (!reviewerNote) {
      noteInput.focus();
      announce(
        status === "pending" ? "提交或重新送审前必须填写流转说明。" : "批准或驳回前必须填写审核说明。",
        "error",
      );
      return;
    }
    const busyLabels = { approved: "批准中…", rejected: "驳回中…", pending: "提交中…" };
    setBusy(button, true, busyLabels[status] || "处理中…");
    try {
      const updated = await apiFetch(reviewUrl(item.item_id), {
        method: "PATCH",
        reviewAuth: true,
        json: {
          expected_version: item.version,
          status,
          reviewer_note: reviewerNote,
          payload_patch: {},
        },
      });
      state.selectedReview = updated;
      await loadReviews();
      await selectReview(updated.item_id);
      const messages = {
        approved: "审核已批准，发布预览已刷新。",
        rejected: "审核已驳回，审计记录已保存。",
        pending: "记录已进入待审核队列，审计版本已更新。",
      };
      announce(messages[status] || "审核状态已更新。", "success");
    } catch (error) {
      if (error.status === 409) {
        announce(`版本冲突：${error.message}。正在刷新最新记录。`, "error");
        await selectReview(item.item_id);
      } else {
        announce(error.message, "error");
      }
    } finally {
      setBusy(button, false);
    }
  }

  async function createReview(event) {
    event.preventDefault();
    const button = q("#create-review");
    setBusy(button, true, "提交中…");
    try {
      const itemType = q("#review-item-type").value;
      const source = q("#review-payload-source").value;
      const payload = source === "custom"
        ? parseJsonInput(q("#review-custom-payload"), "object", "待审核内容")
        : targetRoleFromForm();
      const created = await apiFetch(ROUTES.reviews, {
        method: "POST",
        reviewAuth: true,
        json: {
          item_type: itemType,
          payload,
          status: "pending",
          reviewer_note: q("#review-create-note").value.trim(),
        },
      });
      q("#review-create-note").value = "";
      q("#review-filter-status").value = "pending";
      await loadReviews();
      await selectReview(created.item_id);
      announce("待审核项已创建并加入队列。", "success");
    } catch (error) {
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function toggleGraphSource() {
    const source = q('input[name="graph-source"]:checked').value;
    q("#normalized-jds-fields").hidden = source !== "normalized-jds";
    q("#ability-changes-fields").hidden = source !== "ability-changes";
  }

  function toggleReviewPayload() {
    q("#review-custom-payload-fields").hidden = q("#review-payload-source").value !== "custom";
  }

  function bindEvents() {
    switchTab = setupTabs();
    q("#start-demo").addEventListener("click", () => {
      if (state.overview) preloadDemo(state.overview, true);
      switchTab("tab-diagnosis");
      q("#resume-text").focus();
      announce("演示数据已载入人岗诊断表单。", "success");
    });
    q("#refresh-overview").addEventListener("click", () => loadOverview());
    q("#run-closed-loop").addEventListener("click", runClosedLoop);
    q("#load-published-graph").addEventListener("click", loadPublishedGraph);
    q("#panorama-stack-filter").addEventListener("change", () => renderPanoramaGraph(state.panoramaGraph || {}));
    q("#panorama-level-filter").addEventListener("change", () => renderPanoramaGraph(state.panoramaGraph || {}));
    q("#panorama-search").addEventListener("input", () => renderPanoramaGraph(state.panoramaGraph || {}));
    q("#refresh-pipeline").addEventListener("click", () => loadPipeline());
    q("#add-required-skill").addEventListener("click", () => addSkillRow(q("#required-skill-editor")));
    q("#add-bonus-skill").addEventListener("click", () => addSkillRow(q("#bonus-skill-editor")));
    q("#diagnosis-form").addEventListener("submit", runDiagnosis);
    q("#trust-form").addEventListener("submit", assessTrust);
    qa('input[name="graph-source"]').forEach((input) => input.addEventListener("change", toggleGraphSource));
    q("#graph-form").addEventListener("submit", previewGraph);
    q("#review-payload-source").addEventListener("change", toggleReviewPayload);
    q("#review-item-type").addEventListener("change", (event) => {
      if (event.target.value === "ability_change") {
        q("#review-payload-source").value = "custom";
        toggleReviewPayload();
      }
    });
    q("#review-create-form").addEventListener("submit", createReview);
    q("#review-filter-form").addEventListener("submit", (event) => {
      event.preventDefault();
      loadReviews();
    });
    q("#refresh-reviews").addEventListener("click", loadReviews);
  }

  async function init() {
    bindEvents();
    addSkillRow(q("#required-skill-editor"));
    await loadOverview({ forceDemo: true });
  }

  init();
})();
