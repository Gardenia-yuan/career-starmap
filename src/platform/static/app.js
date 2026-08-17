(() => {
  "use strict";

  const ROUTES = Object.freeze({
    overview: "/api/v1/platform/overview",
    closedLoop: "/api/v1/system/closed-loop",
    runs: "/api/v1/system/runs",
    graphExplore: "/api/v1/graph/explore",
    parseText: "/api/v1/resumes/parse-text",
    parseUpload: "/api/v1/resumes/upload",
    diagnose: "/api/v1/matches/diagnose",
    learningPath: "/api/v1/learning-paths",
  });

  const state = {
    overview: null,
    analysis: null,
    graph: { nodes: [], relationships: [] },
    candidates: [],
    activeCandidate: 0,
  };

  const q = (selector, root = document) => root.querySelector(selector);
  const qa = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const text = (tag, content, className = "") => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = String(content ?? "");
    return node;
  };
  const svgNode = (name, attrs = {}) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, String(value)));
    return node;
  };
  const clear = (node) => node.replaceChildren();
  const clamp = (value, minimum = 0, maximum = 100) => Math.max(minimum, Math.min(maximum, Number(value) || 0));
  const percent = (value) => {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return `${Math.round(Math.abs(number) <= 1 ? number * 100 : number)}%`;
  };
  const dependencyCaptionLimit = 12;
  const truncateDependencyCaption = (value) => {
    const caption = String(value || "");
    return caption.length > dependencyCaptionLimit
      ? `${caption.slice(0, dependencyCaptionLimit - 1).trimEnd()}…`
      : caption;
  };

  class ApiError extends Error {}

  async function apiFetch(path, { method = "GET", json, form, timeout = 30000 } = {}) {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeout);
    const headers = { Accept: "application/json" };
    let body;
    if (json !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(json);
    } else if (form) {
      body = form;
    }
    try {
      const response = await fetch(path, { method, headers, body, signal: controller.signal });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = payload?.detail;
        const message = typeof detail === "string" ? detail : detail?.message || payload?.message || `请求失败（${response.status}）`;
        throw new ApiError(message);
      }
      return payload && Object.prototype.hasOwnProperty.call(payload, "data") ? payload.data : payload;
    } catch (error) {
      if (error?.name === "AbortError") throw new ApiError("请求超时，请稍后重试。");
      if (error instanceof ApiError) throw error;
      throw new ApiError("无法连接到分析服务，请确认系统已经启动。");
    } finally {
      window.clearTimeout(timer);
    }
  }

  function announce(message, kind = "info") {
    const status = q("#app-status");
    status.textContent = message;
    status.dataset.kind = kind;
  }

  function setBusy(button, busy, label) {
    button.setAttribute("aria-busy", String(busy));
    if (busy) {
      button.dataset.label = button.textContent.trim();
      button.textContent = label;
      button.disabled = true;
    } else {
      button.textContent = button.dataset.label || button.textContent;
      button.disabled = false;
    }
  }

  const pageTitles = {
    "tab-discovery": "新岗位发现",
    "tab-evolution": "岗位演化",
    "tab-graph": "能力图谱",
    "tab-career": "职业诊断",
  };

  function activateTab(tab, focus = false) {
    document.body.dataset.workspace = tab.id.replace("tab-", "");
    qa('[role="tab"]').forEach((item) => {
      const selected = item === tab;
      item.setAttribute("aria-selected", String(selected));
      item.tabIndex = selected ? 0 : -1;
      q(`#${item.getAttribute("aria-controls")}`).hidden = !selected;
    });
    q("#header-title").textContent = pageTitles[tab.id];
    document.title = `${pageTitles[tab.id]} · 职海星图`;
    if (focus) tab.focus();
    document.body.classList.remove("nav-open");
    q(".mobile-menu").setAttribute("aria-expanded", "false");
  }

  function setupNavigation() {
    const tabs = qa('[role="tab"]');
    tabs.forEach((tab, index) => {
      tab.addEventListener("click", () => activateTab(tab));
      tab.addEventListener("keydown", (event) => {
        const moves = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };
        if (!(event.key in moves)) return;
        event.preventDefault();
        activateTab(tabs[(index + moves[event.key] + tabs.length) % tabs.length], true);
      });
    });
    q(".mobile-menu").addEventListener("click", (event) => {
      const open = document.body.classList.toggle("nav-open");
      event.currentTarget.setAttribute("aria-expanded", String(open));
    });
    activateTab(tabs.find((tab) => tab.getAttribute("aria-selected") === "true") || tabs[0]);
  }

  function normalizeSkillName(item) {
    return typeof item === "string" ? item : item?.skill || item?.name || item?.standard_name || "";
  }

  function chipList(items, variant = "") {
    const list = document.createElement("div");
    list.className = `chip-list ${variant}`.trim();
    const names = (items || []).map(normalizeSkillName).filter(Boolean);
    if (!names.length) list.append(text("span", "暂无", "muted"));
    names.forEach((name) => list.append(text("span", name, "skill-chip")));
    return list;
  }

  function detailSection(title, items, type = "chips") {
    const section = document.createElement("section");
    section.className = "definition-section";
    section.append(text("h3", title));
    if (type === "list") {
      const list = document.createElement("ul");
      (items || []).map((item) => typeof item === "string" ? item : item?.text || item?.name || item?.responsibility).filter(Boolean).forEach((item) => list.append(text("li", item)));
      if (!list.children.length) list.append(text("li", "暂无明确条目", "muted"));
      section.append(list);
    } else {
      section.append(chipList(items));
    }
    return section;
  }

  function candidateName(candidate) {
    const alias = (candidate?.aliases || []).find((name) => name !== candidate?.nearest_existing_job);
    const clusterName = String(candidate?.tentative_name || "");
    let readableClusterName = "";
    if (clusterName.includes("Agent") && clusterName.includes("Spring Cloud")) readableClusterName = "智能体平台工程师";
    else if (clusterName.includes("Redis") && clusterName.includes("Kafka")) readableClusterName = "云原生数据中间件工程师";
    else if (clusterName.includes("Java") && clusterName.includes("Kubernetes")) readableClusterName = "云原生 Java 工程师";
    return candidate?.display_name || candidate?.role_name || readableClusterName || alias || clusterName || "待核验新岗位";
  }

  function renderCandidateList() {
    const container = q("#candidate-list");
    clear(container);
    const keyword = q("#candidate-search").value.trim().toLowerCase();
    const visible = state.candidates.filter((candidate) => {
      const haystack = [candidateName(candidate), ...(candidate.required_skills || []).map(normalizeSkillName)].join(" ").toLowerCase();
      return !keyword || haystack.includes(keyword);
    });
    if (!visible.length) {
      container.append(text("div", state.candidates.length ? "没有符合条件的候选岗位" : "运行分析后显示新岗位候选", "list-placeholder"));
      return;
    }
    visible.forEach((candidate) => {
      const originalIndex = state.candidates.indexOf(candidate);
      const button = document.createElement("button");
      button.type = "button";
      button.className = `candidate-row${originalIndex === state.activeCandidate ? " selected" : ""}`;
      button.append(text("strong", candidateName(candidate)), text("span", percent(candidate.overall_score || candidate.credibility_score)), text("span", `↑ ${percent(candidate.demand_strength_score || candidate.novelty_score)}`, "trend"));
      button.addEventListener("click", () => {
        state.activeCandidate = originalIndex;
        renderCandidateList();
        renderDiscoveryDetail(candidate, originalIndex === 0 ? state.analysis?.discovery?.job_definition : null);
      });
      container.append(button);
    });
  }

  function renderDiscoveryDetail(candidate, suppliedDefinition) {
    const definition = suppliedDefinition || candidate || {};
    const container = q("#discovery-result");
    clear(container);
    const header = document.createElement("header");
    header.className = "definition-header";
    const titleBlock = document.createElement("div");
    titleBlock.append(text("h2", definition.role_name || candidateName(candidate)), text("p", candidate?.classification_reason || candidate?.difference_from_existing_job || "该岗位由跨来源能力簇和既有岗位基线对比产生。"));
    const score = document.createElement("div");
    score.className = "confidence-meter";
    score.append(text("span", "证据置信度"), text("strong", percent(candidate?.overall_score || candidate?.credibility_score)));
    const meter = document.createElement("i");
    meter.style.setProperty("--meter", `${clamp((candidate?.overall_score || candidate?.credibility_score || 0) * 100)}%`);
    score.append(meter);
    header.append(titleBlock, score);
    container.append(header);
    const body = document.createElement("div");
    body.className = "definition-body";
    body.append(
      detailSection("核心职责", definition.core_responsibilities || candidate?.core_responsibilities, "list"),
      detailSection("必备技能", definition.required_skills || candidate?.required_skills),
      detailSection("加分技能", definition.bonus_skills || candidate?.bonus_skills),
      detailSection("典型应用场景", definition.typical_scenarios || candidate?.typical_scenarios),
    );
    container.append(body);
    const evidenceCount = definition.evidence_summary?.retrieved_jd_count || candidate?.representative_jd_ids?.length || candidate?.evidence_ids?.length || 0;
    const evidence = document.createElement("footer");
    evidence.className = "evidence-band";
    evidence.append(text("strong", `${evidenceCount} 条代表性岗位数据`), text("span", "结论将在人工核验后进入正式图谱"));
    container.append(evidence);
  }

  function renderDiscovery(result) {
    const uniqueCandidates = new Map();
    (result.discovery?.candidates || []).forEach((candidate, index) => {
      const key = candidate.candidate_id || `${candidate.tentative_name || "candidate"}-${index}`;
      if (!uniqueCandidates.has(key)) uniqueCandidates.set(key, candidate);
    });
    state.candidates = [...uniqueCandidates.values()];
    const selected = result.discovery?.selected_candidate;
    const selectedKey = selected?.candidate_id;
    const selectedIndex = state.candidates.findIndex((candidate) => candidate.candidate_id === selectedKey);
    if (selected && selectedIndex < 0) state.candidates.unshift(selected);
    if (selectedIndex > 0) state.candidates.unshift(state.candidates.splice(selectedIndex, 1)[0]);
    if (state.candidates[0] && result.discovery?.job_definition?.role_name) {
      state.candidates[0] = { ...state.candidates[0], display_name: result.discovery.job_definition.role_name };
    }
    state.activeCandidate = 0;
    renderCandidateList();
    renderDiscoveryDetail(selected || state.candidates[0] || {}, result.discovery?.job_definition);
  }

  const changeLabel = (type) => {
    const value = String(type || "变化");
    if (value.includes("删除") || value.includes("弱化")) return "removed";
    if (value.includes("持续") || value.includes("核心")) return "stable";
    return "added";
  };

  function renderEvolution(result) {
    const changes = [...(result.evolution?.changes || [])].sort((a, b) => Number(b.change_strength || 0) - Number(a.change_strength || 0));
    const counts = { added: 0, stable: 0, removed: 0 };
    changes.forEach((item) => { counts[changeLabel(item.change_type)] += 1; });
    const summary = q("#evolution-summary");
    clear(summary);
    [["新增 / 增强", counts.added, "added"], ["持续核心", counts.stable, "stable"], ["删除 / 弱化", counts.removed, "removed"]].forEach(([label, value, type]) => {
      const item = document.createElement("span");
      item.className = type;
      item.append(text("strong", value), text("small", label));
      summary.append(item);
    });
    const container = q("#evolution-result");
    clear(container);
    if (!changes.length) {
      container.append(text("p", "当前时间窗口没有达到输出门槛的能力变化。", "empty-copy"));
      return;
    }
    const groups = [["新增与增强能力", "added"], ["持续核心能力", "stable"], ["弱化与删除候选", "removed"]];
    groups.forEach(([titleLabel, type]) => {
      const section = document.createElement("section");
      section.className = `change-group ${type}`;
      section.append(text("h2", titleLabel));
      const rows = document.createElement("div");
      rows.className = "change-rows";
      changes.filter((item) => changeLabel(item.change_type) === type).slice(0, 18).forEach((change) => {
        const row = document.createElement("article");
        row.className = "change-row";
        const main = document.createElement("div");
        main.append(text("strong", change.item_name || "未命名能力"), text("span", change.change_type || "变化", "change-type"));
        const frequency = document.createElement("div");
        frequency.className = "frequency";
        frequency.append(text("span", percent(change.baseline_frequency)), text("i", "→"), text("strong", percent(change.current_frequency)));
        const evidence = text("span", `${(change.representative_jd_ids || []).length} 条证据`, "evidence-count");
        row.append(main, frequency, evidence);
        rows.append(row);
      });
      if (!rows.children.length) rows.append(text("p", "本组暂无达到阈值的变化。", "muted"));
      section.append(rows);
      container.append(section);
    });
  }

  const nodeKey = (node) => String(node?.key || node?.id || "");
  const nodeName = (node) => node?.properties?.name || node?.name || node?.label || "未命名节点";
  const nodeType = (node) => String(node?.label || node?.type || "Node").toLowerCase();

  function populateGraphFilters(graph) {
    const select = q("#panorama-stack-filter");
    const previous = select.value;
    clear(select);
    select.append(new Option("全部技术栈", ""));
    const stacks = new Set((graph.nodes || []).map((node) => node.properties?.technology_stack || node.properties?.category).filter(Boolean));
    [...stacks].sort().forEach((stack) => select.append(new Option(stack, stack)));
    if ([...select.options].some((option) => option.value === previous)) select.value = previous;
  }

  function inspectGraphNode(node, relationships) {
    const container = q("#panorama-inspector");
    clear(container);
    container.append(text("span", "节点详情", "section-label"), text("h2", nodeName(node)), text("p", ({ position: "岗位", skill: "技能", responsibility: "职责", scenario: "应用场景" })[nodeType(node)] || node.label || "节点", "node-category"));
    const props = node.properties || {};
    const list = document.createElement("dl");
    [["技术栈", props.technology_stack || props.category], ["能力级别", props.skill_level], ["稳定标识", nodeKey(node)], ["关联关系", relationships.length]].filter(([, value]) => value !== undefined && value !== "").forEach(([label, value]) => {
      list.append(text("dt", label), text("dd", value));
    });
    container.append(list);
    const evidence = relationships.flatMap((item) => item.properties?.evidence_ids || []);
    if (evidence.length) container.append(text("p", `${new Set(evidence).size} 条可追溯证据`, "inspector-evidence"));
  }

  function renderGraph(graph = state.graph) {
    state.graph = graph || { nodes: [], relationships: [] };
    const allNodes = state.graph.nodes || [];
    const allRelationships = state.graph.relationships || [];
    const stack = q("#panorama-stack-filter").value;
    const level = q("#panorama-level-filter").value;
    const keyword = q("#panorama-search").value.trim().toLowerCase();
    const primary = allNodes.filter((node) => {
      const props = node.properties || {};
      return (!stack || props.technology_stack === stack || props.category === stack)
        && (!level || props.skill_level === level)
        && (!keyword || nodeName(node).toLowerCase().includes(keyword));
    });
    const allowed = new Set(primary.slice(0, 42).map(nodeKey));
    const relationships = allRelationships.filter((rel) => allowed.has(nodeKey(rel.from)) && allowed.has(nodeKey(rel.to))).slice(0, 80);
    const nodes = primary.slice(0, 42);
    const svg = q("#panorama-graph");
    clear(svg);
    if (!nodes.length) {
      const empty = document.createElementNS("http://www.w3.org/2000/svg", "text");
      empty.setAttribute("x", "500"); empty.setAttribute("y", "300"); empty.setAttribute("text-anchor", "middle"); empty.textContent = allNodes.length ? "没有符合筛选条件的节点" : "运行分析后显示能力图谱";
      svg.append(empty);
      q("#panorama-summary").textContent = "暂无可展示的图谱数据。";
      return;
    }
    const positions = new Map();
    const center = { x: 500, y: 300 };
    const positionNodes = nodes.filter((node) => nodeType(node) === "position");
    const otherNodes = nodes.filter((node) => nodeType(node) !== "position");
    positionNodes.forEach((node, index) => positions.set(nodeKey(node), { x: center.x + (index - (positionNodes.length - 1) / 2) * 190, y: center.y }));
    otherNodes.forEach((node, index) => {
      const angle = (Math.PI * 2 * index) / Math.max(otherNodes.length, 1) - Math.PI / 2;
      const radius = 185 + (index % 3) * 52;
      positions.set(nodeKey(node), { x: center.x + Math.cos(angle) * radius, y: center.y + Math.sin(angle) * radius });
    });
    relationships.forEach((rel) => {
      const from = positions.get(nodeKey(rel.from)); const to = positions.get(nodeKey(rel.to));
      if (!from || !to) return;
      svg.append(svgNode("line", { x1: from.x, y1: from.y, x2: to.x, y2: to.y, class: String(rel.type || "").includes("CANDIDATE") ? "candidate" : "verified" }));
    });
    nodes.forEach((node) => {
      const point = positions.get(nodeKey(node));
      const group = svgNode("g", { class: `graph-node ${nodeType(node)}`, tabindex: "0", role: "button", transform: `translate(${point.x} ${point.y})` });
      group.append(svgNode("circle", { r: nodeType(node) === "position" ? 14 : 10 }));
      const label = svgNode("text", { x: "16", y: "4" });
      const name = nodeName(node); label.textContent = name.length > 13 ? `${name.slice(0, 12)}…` : name;
      group.append(label);
      const inspect = () => inspectGraphNode(node, allRelationships.filter((rel) => nodeKey(rel.from) === nodeKey(node) || nodeKey(rel.to) === nodeKey(node)));
      group.addEventListener("click", inspect);
      group.addEventListener("keydown", (event) => { if (["Enter", " "].includes(event.key)) { event.preventDefault(); inspect(); } });
      svg.append(group);
    });
    q("#panorama-summary").textContent = `显示 ${nodes.length}/${allNodes.length} 个节点、${relationships.length}/${allRelationships.length} 条关系。`;
  }

  function hydrateAnalysis(result) {
    state.analysis = result;
    state.graph = result.graph || { nodes: [], relationships: [] };
    renderDiscovery(result);
    renderEvolution(result);
    populateGraphFilters(state.graph);
    renderGraph(state.graph);
    const target = result.discovery?.job_definition;
    if (target) populateTarget(target);
  }

  async function runAnalysis() {
    const button = q("#run-analysis");
    setBusy(button, true, "正在分析…");
    announce("正在分析多年度、多来源岗位数据…");
    try {
      const result = await apiFetch(ROUTES.closedLoop, { method: "POST", json: { use_demo_data: true }, timeout: 90000 });
      hydrateAnalysis(result);
      q("#dataset-time").textContent = `最近分析：${new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(new Date())}`;
      activateTab(q("#tab-discovery"));
      announce(`岗位分析完成：发现 ${state.candidates.length} 个候选，识别 ${(result.evolution?.changes || []).length} 项能力变化。`, "success");
    } catch (error) {
      announce(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function splitSkills(value) {
    return [...new Set(String(value || "").split(/[,，、\n]+/).map((item) => item.trim()).filter(Boolean))];
  }

  function populateTarget(target) {
    q("#target-role").value = target.role_name || "";
    q("#target-education").value = target.minimum_education || "";
    q("#target-experience").value = target.minimum_experience_years ?? "";
    q("#required-skills").value = (target.required_skills || []).map(normalizeSkillName).filter(Boolean).join("，");
    q("#bonus-skills").value = (target.bonus_skills || []).map(normalizeSkillName).filter(Boolean).join("，");
  }

  function targetFromForm() {
    const required = splitSkills(q("#required-skills").value);
    if (!q("#target-role").value.trim()) throw new Error("请选择或输入目标岗位。");
    if (!required.length) throw new Error("目标岗位至少需要一项必备技能。");
    return {
      role_name: q("#target-role").value.trim(),
      required_skills: required.map((skill) => ({ skill, status: "已验证", confidence: 1 })),
      bonus_skills: splitSkills(q("#bonus-skills").value).map((skill) => ({ skill, status: "已验证", confidence: 1 })),
      minimum_education: q("#target-education").value || undefined,
      minimum_experience_years: q("#target-experience").value === "" ? undefined : Number(q("#target-experience").value),
    };
  }

  function resultHeading(index, title, subtitle) {
    const header = document.createElement("header");
    header.className = "result-heading";
    header.append(text("span", index), (() => { const block = document.createElement("div"); block.append(text("h2", title), text("p", subtitle)); return block; })());
    return header;
  }

  function renderProfile(profile) {
    const container = q("#profile-result"); clear(container);
    container.append(resultHeading("02", "解析后的个人画像", `解析置信度 ${percent(profile.parse_confidence)} · 识别 ${(profile.skills || []).length} 项技能`));
    const meta = document.createElement("div"); meta.className = "profile-meta";
    [["学历", profile.education_level || "未识别"], ["经验", profile.experience_years == null ? "未识别" : `${profile.experience_years} 年`], ["文档类型", String(profile.source_type || "text").toUpperCase()]].forEach(([label, value]) => { const item = document.createElement("span"); item.append(text("small", label), text("strong", value)); meta.append(item); });
    container.append(meta, chipList(profile.skills));
  }

  function scoreBar(label, value) {
    const item = document.createElement("div"); item.className = "score-item";
    const head = document.createElement("div"); head.append(text("span", label), text("strong", Math.round(Number(value) || 0)));
    const track = document.createElement("i"); track.style.setProperty("--score", `${clamp(value)}%`);
    item.append(head, track); return item;
  }

  function renderMatch(match) {
    const container = q("#match-result"); clear(container);
    container.append(resultHeading("01", "匹配结果", `${match.role_name || "目标岗位"} · ${match.decision || "综合评估"}`));
    const layout = document.createElement("div"); layout.className = "match-layout";
    const total = document.createElement("div"); total.className = "total-score"; total.append(text("strong", Math.round(Number(match.score) || 0)), text("span", "/ 100"), text("small", "综合匹配度"));
    const dimensions = document.createElement("div"); dimensions.className = "dimension-scores";
    const labels = { required_skills: "必备技能", bonus_skills: "加分技能", skill_level: "技能等级", education: "学历", experience: "经验" };
    Object.entries(match.dimension_scores || {}).forEach(([name, value]) => dimensions.append(scoreBar(labels[name] || name, value)));
    layout.append(total, dimensions); container.append(layout);
    if (match.explanation) container.append(text("p", match.explanation, "result-explanation"));
  }

  function renderGap(match) {
    const container = q("#gap-result"); clear(container);
    const gaps = [...(match.missing_required_skills || [])];
    const levelGaps = match.level_gaps || [];
    container.append(resultHeading("03", "能力差距分析", gaps.length || levelGaps.length ? "优先补齐必备技能，再提升关键能力等级" : "当前必备能力已基本覆盖"));
    const rows = document.createElement("div"); rows.className = "gap-rows";
    const missing = document.createElement("section"); missing.append(text("h3", "缺失技能"), chipList(gaps, "missing"));
    const levels = document.createElement("section"); levels.append(text("h3", "等级差距"));
    if (levelGaps.length) levelGaps.forEach((gap) => { const row = document.createElement("div"); row.className = "level-gap"; row.append(text("strong", gap.skill), text("span", `${gap.current || "unknown"} → ${gap.required || "unknown"}`)); levels.append(row); });
    else levels.append(text("p", "暂无明确等级差距", "muted"));
    rows.append(missing, levels); container.append(rows);
  }

  function setLearningState(kind, message) {
    const status = q("#learning-state");
    status.dataset.state = kind;
    status.textContent = message;
  }

  function clearLearningOutput() {
    clear(q("#learning-groups"));
    clear(q("#skill-dependency-graph"));
    clear(q("#dependency-list"));
    clear(q("#learning-timeline"));
  }

  function safeExternalUrl(value) {
    try {
      const url = new URL(String(value || ""));
      return ["http:", "https:"].includes(url.protocol) ? url.href : "";
    } catch {
      return "";
    }
  }

  function renderLearningGroups(path) {
    const container = q("#learning-groups");
    const groups = Array.isArray(path?.groups) ? path.groups : [];
    const features = path?.features && typeof path.features === "object" ? path.features : {};
    const resources = path?.resources && typeof path.resources === "object" ? path.resources : {};
    if (!groups.length) {
      container.append(text("p", "本次结果未返回阶段分组。", "learning-empty"));
      return;
    }
    groups.forEach((group, index) => {
      const section = document.createElement("section");
      section.className = "learning-group";
      section.setAttribute("role", "listitem");
      const header = document.createElement("header");
      const order = Number.isFinite(Number(group?.order)) ? Number(group.order) : index + 1;
      const skills = Array.isArray(group?.skills) ? group.skills.map(String).filter(Boolean) : [];
      header.append(
        text("h4", `阶段 ${order} · ${group?.phase || "未标注阶段"}`),
        text("span", `${skills.length} 项能力`),
      );
      section.append(header);
      skills.forEach((skill) => {
        const row = document.createElement("div");
        row.className = "learning-skill-row";
        row.append(text("strong", skill));
        const feature = features[skill];
        if (feature?.brief) row.append(text("p", feature.brief));
        const skillResources = Array.isArray(resources[skill]) ? resources[skill] : [];
        if (skillResources.length) {
          const list = document.createElement("ul");
          list.className = "learning-resources";
          skillResources.forEach((resource) => {
            const item = document.createElement("li");
            const title = String(resource?.title || resource?.name || "学习资源");
            const href = safeExternalUrl(resource?.url);
            if (href) {
              const link = text("a", title);
              link.href = href;
              link.target = "_blank";
              link.rel = "noopener noreferrer";
              link.setAttribute("aria-label", `${title}（在新窗口打开）`);
              item.append(link);
            } else {
              item.append(text("span", title));
            }
            if (resource?.provider) item.append(text("small", resource.provider));
            list.append(item);
          });
          row.append(list);
        }
        section.append(row);
      });
      container.append(section);
    });
  }

  function renderDependencyGraph(path) {
    const svg = q("#skill-dependency-graph");
    const status = q("#dependency-graph-status");
    const dependencyList = q("#dependency-list");
    const steps = Array.isArray(path?.steps) ? path.steps : [];
    const skills = [...new Set(steps.map((step) => String(step?.skill || "")).filter(Boolean))];
    const skillSet = new Set(skills);
    const edges = (Array.isArray(path?.dependency_edges) ? path.dependency_edges : []).filter(
      (edge) => skillSet.has(String(edge?.prerequisite || "")) && skillSet.has(String(edge?.dependent || "")),
    );
    const width = 720;
    const columnCount = Math.min(3, Math.max(skills.length, 1));
    const rowCount = Math.max(1, Math.ceil(skills.length / columnCount));
    const rowGap = 112;
    const height = Math.max(260, rowCount * rowGap + 56);
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.style.height = `${height}px`;
    Object.entries({ role: "img", "aria-label": "学习路径技能依赖图" }).forEach(([key, value]) => svg.setAttribute(key, value));

    if (!skills.length) {
      dependencyList.append(text("li", "当前没有必须补齐的技能依赖。", "dependency-empty"));
      status.textContent = "当前没有必须补齐的技能依赖。";
      return;
    }

    const defs = svgNode("defs");
    const marker = svgNode("marker", { id: "dependency-arrow", viewBox: "0 0 10 10", refX: 8, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" });
    marker.append(svgNode("path", { d: "M 0 0 L 10 5 L 0 10 z" }));
    defs.append(marker);
    svg.append(defs);

    const positions = new Map();
    skills.forEach((skill, index) => {
      const row = Math.floor(index / columnCount);
      const offset = index % columnCount;
      const column = row % 2 === 0 ? offset : columnCount - 1 - offset;
      const x = ((column + 1) * width) / (columnCount + 1);
      const y = 54 + row * rowGap;
      positions.set(skill, { x, y });
    });
    edges.forEach((edge) => {
      const from = positions.get(String(edge.prerequisite));
      const to = positions.get(String(edge.dependent));
      if (!from || !to) return;
      const deltaX = to.x - from.x;
      const deltaY = to.y - from.y;
      const distance = Math.hypot(deltaX, deltaY) || 1;
      const offsetX = (deltaX / distance) * 26;
      const offsetY = (deltaY / distance) * 26;
      svg.append(svgNode("line", {
        x1: from.x + offsetX,
        y1: from.y + offsetY,
        x2: to.x - offsetX,
        y2: to.y - offsetY,
        "marker-end": "url(#dependency-arrow)",
      }));
    });
    skills.forEach((skill) => {
      const point = positions.get(skill);
      if (!point) return;
      const incoming = edges.filter((edge) => String(edge.dependent) === skill).map((edge) => String(edge.prerequisite));
      const label = incoming.length ? `${skill}，前置技能：${incoming.join("、")}` : `${skill}，无路径内前置技能`;
      const node = svgNode("g", {
        class: "dependency-node",
        transform: `translate(${point.x} ${point.y})`,
        tabindex: 0,
        role: "img",
        "aria-label": label,
      });
      node.append(svgNode("circle", { r: 22 }));
      const title = svgNode("title");
      title.textContent = label;
      const caption = svgNode("text", {
        class: "dependency-caption",
        x: 0,
        y: 42,
        "text-anchor": "middle",
      });
      caption.textContent = truncateDependencyCaption(skill);
      node.append(title, caption);
      svg.append(node);

      const dependencyItem = document.createElement("li");
      dependencyItem.append(text("strong", skill));
      dependencyItem.append(text("span", incoming.length ? `前置技能：${incoming.join("、")}` : "无路径内前置技能"));
      dependencyList.append(dependencyItem);
    });
    status.textContent = edges.length
      ? `已展示 ${skills.length} 项技能与 ${edges.length} 条依赖关系，方向为前置技能到目标技能。`
      : `已展示 ${skills.length} 项技能；当前路径没有显式依赖关系。`;
  }

  function renderLearningTimeline(path) {
    const list = q("#learning-timeline");
    const steps = Array.isArray(path?.steps) ? path.steps : [];
    steps.forEach((step, index) => {
      const item = document.createElement("li");
      item.append(text("span", step?.order || index + 1));
      const body = document.createElement("div");
      body.append(text("h3", `${step?.skill || "学习任务"} · ${step?.phase || "能力提升"}`));
      if (step?.objective) body.append(text("p", step.objective));
      const meta = document.createElement("dl");
      if (Array.isArray(step?.prerequisites) && step.prerequisites.length) meta.append(text("dt", "前置"), text("dd", step.prerequisites.join("、")));
      if (step?.acceptance_criteria) meta.append(text("dt", "验收"), text("dd", step.acceptance_criteria));
      if (meta.children.length) body.append(meta);
      item.append(body);
      list.append(item);
    });
    if (!steps.length) list.append(text("li", "当前没有必须补齐的学习任务。", "no-step"));
  }

  function renderLearning(path) {
    clearLearningOutput();
    const steps = Array.isArray(path?.steps) ? path.steps : [];
    const groups = Array.isArray(path?.groups) ? path.groups : [];
    const heading = q("#learning-heading");
    clear(heading);
    heading.append(resultHeading("04", "学习路径", steps.length ? `${groups.length} 个学习阶段 · ${steps.length} 项可验收任务` : "当前没有必须补齐的学习任务"));
    renderLearningGroups(path);
    renderDependencyGraph(path);
    renderLearningTimeline(path);
    setLearningState(steps.length ? "success" : "empty", steps.length ? "学习路径已生成，可按阶段查看依赖关系与学习任务。" : "当前能力已覆盖目标岗位的已验证必备要求。");
  }

  async function runDiagnosis(event) {
    event.preventDefault();
    const button = q("#run-diagnosis"); const results = q("#diagnosis-results");
    results.hidden = false;
    ["#match-result", "#profile-result", "#gap-result"].forEach((selector) => clear(q(selector)));
    qa(".diagnosis-steps li").forEach((item, index) => {
      item.classList.remove("complete");
      item.classList.toggle("active", index === 0);
    });
    clearLearningOutput();
    q("#dependency-graph-status").textContent = "正在准备技能依赖关系。";
    const learningHeading = q("#learning-heading");
    clear(learningHeading);
    learningHeading.append(resultHeading("04", "学习路径", "正在读取技能依赖与阶段数据"));
    setLearningState("loading", "正在生成依赖关系与阶段化学习路径…");
    setBusy(button, true, "正在生成诊断…"); announce("正在解析简历并计算岗位匹配…");
    try {
      const target = targetFromForm(); const file = q("#resume-file").files[0]; const resumeText = q("#resume-text").value.trim();
      if (file?.size > 10 * 1024 * 1024) throw new Error("简历文件不能超过 10 MB。");
      if (!file && resumeText.length < 3) throw new Error("请上传简历或粘贴至少 3 个字符的简历文本。");
      let profile;
      if (file) { const form = new FormData(); form.append("file", file); profile = await apiFetch(ROUTES.parseUpload, { method: "POST", form, timeout: 140000 }); }
      else profile = await apiFetch(ROUTES.parseText, { method: "POST", json: { text: resumeText } });
      const diagnosis = await apiFetch(ROUTES.diagnose, { method: "POST", json: { resume_profile: profile, target_role: target } });
      const match = diagnosis.match || diagnosis.match_result || diagnosis;
      let learning = diagnosis.learning_path;
      if (!learning) {
        const known = (profile.skills || []).map(normalizeSkillName).filter(Boolean);
        learning = await apiFetch(ROUTES.learningPath, { method: "POST", json: { match_result: match, known_skills: known } });
      }
      renderMatch(match); renderProfile(profile); renderGap(match); renderLearning(learning);
      qa(".diagnosis-steps li").forEach((item) => item.classList.add("complete"));
      announce("职业诊断已生成，可依次查看匹配、差距和学习路径。", "success");
      const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      results.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
    } catch (error) {
      clearLearningOutput();
      clear(learningHeading);
      learningHeading.append(resultHeading("04", "学习路径", "学习路径生成失败，请调整输入后重试"));
      setLearningState("error", error.message);
      q("#dependency-graph-status").textContent = "学习路径生成失败；请根据错误提示调整输入后重试。";
      announce(error.message, "error");
    }
    finally { setBusy(button, false); }
  }

  async function loadLatestGraph() {
    const button = q("#load-graph"); setBusy(button, true, "读取中…");
    try {
      const result = await apiFetch(ROUTES.graphExplore);
      const published = result.published_graph || {}; const graph = (published.nodes || []).length ? published : result.latest_preview_graph;
      state.graph = graph || { nodes: [], relationships: [] }; populateGraphFilters(state.graph); renderGraph(state.graph);
      announce((published.nodes || []).length ? "已读取发布图谱。" : "已读取最近一次岗位分析图谱。", "success");
    } catch (error) { announce(error.message, "error"); }
    finally { setBusy(button, false); }
  }

  async function loadInitialData() {
    try {
      const [overview, runs] = await Promise.all([apiFetch(ROUTES.overview), apiFetch(`${ROUTES.runs}?limit=1`)]);
      state.overview = overview; populateTarget(overview.demo_target || {}); q("#resume-text").value = overview.demo_resume || "";
      q("#dataset-time").textContent = "数据范围：新一代信息技术岗位";
      if (runs?.length) {
        const latest = await apiFetch(`${ROUTES.runs}/${runs[0].run_id}`); hydrateAnalysis(latest);
        q("#dataset-time").textContent = `最近分析：${new Date(runs[0].created_at || Date.now()).toLocaleString("zh-CN")}`;
        announce("已载入最近一次岗位分析结果。", "success");
      } else announce("系统已就绪，可运行岗位分析或直接进行职业诊断。", "success");
    } catch (error) { announce(error.message, "error"); }
  }

  function setup() {
    setupNavigation();
    q("#run-analysis").addEventListener("click", runAnalysis);
    qa(".start-analysis").forEach((button) => button.addEventListener("click", runAnalysis));
    q("#candidate-search").addEventListener("input", renderCandidateList);
    q("#load-graph").addEventListener("click", loadLatestGraph);
    ["#panorama-stack-filter", "#panorama-level-filter"].forEach((selector) => q(selector).addEventListener("change", () => renderGraph()));
    q("#panorama-search").addEventListener("input", () => renderGraph());
    q("#diagnosis-form").addEventListener("submit", runDiagnosis);
    q("#resume-file").addEventListener("change", (event) => { const name = event.target.files[0]?.name; if (name) q(".upload-field strong").textContent = name; });
    loadInitialData();
  }

  document.addEventListener("DOMContentLoaded", setup);
})();
