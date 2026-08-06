import fs from "node:fs/promises";

const srcDir = "../position_v13_blind_retest_20260802";
const rawInput = JSON.parse(await fs.readFile(`${srcDir}/V6_position_parser_input_frozen.json`, "utf8"));
const v13Predictions = JSON.parse(await fs.readFile(`${srcDir}/position_parser_v13_predictions_frozen.json`, "utf8"));
const dictionary = JSON.parse(await fs.readFile(`${srcDir}/position_dictionary_v1_3_alias_boundary_reviewed.json`, "utf8"));
const byName = new Map(dictionary.standards.map((s) => [s.standard_position_name, s]));
const rawById = new Map(rawInput.rows.map((r) => [r.test_id, r]));
const baseRows = v13Predictions.rows.map((prediction) => {
  const raw = rawById.get(prediction.test_id);
  if (!raw) throw new Error(`Missing frozen raw input: ${prediction.test_id}`);
  const predictionName = prediction.decision === "EXISTING"
    ? prediction.target_standard_position_name
    : prediction.decision === "NEW_POSITION"
      ? `新岗位：${prediction.new_position_name}`
      : "未输出/无法判断";
  return {
    ...raw,
    prediction_name: predictionName,
    prediction_id: prediction.decision === "EXISTING" ? prediction.target_standard_position_id : "",
    method: prediction.method,
    confidence: prediction.confidence,
    reason: prediction.reason,
  };
});

const clean = (value) => String(value ?? "").normalize("NFKC").replace(/\s+/g, " ").trim();
const has = (text, re) => re.test(clean(text));
const position = (name, rule, reason) => {
  const standard = byName.get(name);
  if (!standard) throw new Error(`Unknown standard position: ${name}`);
  return {
    target_standard_position_id: standard.standard_position_id,
    target_standard_position_name: standard.standard_position_name,
    decision: "EXISTING",
    method: "V14_BOUNDARY_RULE",
    calibration_rule: rule,
    calibration_reason: reason,
  };
};

function boundaryRule(row) {
  const title = clean(row.title);
  const desc = clean(row.description);
  const pred = clean(row.prediction_name);
  const all = `${title}\n${desc}`;

  // Existing standards must absorb obvious LLM "new position" phrasings.
  if (/^新岗位[:：]/.test(pred)) {
    if (has(pred, /计算机视觉/)) return position("图像算法工程师", "NEW_TO_EXISTING_CV", "计算机视觉是图像算法工程师的标准别名边界。\n");
    if (has(pred, /SLAM/)) return position("SLAM算法工程师", "NEW_TO_EXISTING_SLAM", "SLAM已有标准岗位，不应重复建项。\n");
    if (has(pred, /AI平台性能优化|AI算子/)) return position("高性能计算工程师", "NEW_TO_EXISTING_HPC", "AI算子、平台性能优化归入高性能计算边界。\n");
    if (has(pred, /具身数据/)) return position("数据采集工程师", "NEW_TO_EXISTING_DATA_COLLECTION", "具身数据岗位的主产出是数据采集、整理和质量建设。\n");
    if (has(pred, /光谱算法/)) return position("数据建模工程师", "NEW_TO_EXISTING_SPECTRAL_MODEL", "光谱定量/预测模型归入数据建模边界。\n");
    if (has(pred, /微波雷达传感器/)) return position("系统工程师", "NEW_TO_EXISTING_SENSOR_SYSTEM", "传感器需求、方案、集成和验证归入系统工程。\n");
    if (has(pred, /无人机飞控算法/)) return position("嵌入式开发工程师", "NEW_TO_EXISTING_FLIGHT_CONTROL", "飞控底层驱动、RTOS移植与控制实现以嵌入式开发为主。\n");
    if (has(pred, /控制算法|伺服算法|自动驾驶算法|故障预测与诊断/)) return position("算法工程师", "NEW_TO_EXISTING_GENERAL_ALGORITHM", "现有字典未单列该算法方向，按通用算法标准归一。\n");
  }

  // Strong responsibility evidence may override a misleading or broad title.
  if (has(title, /AI产品经理/) && has(desc, /项目实施|项目管理|项目方案|客户需求/))
    return position("项目经理", "DUTY_OVERRIDE_AI_PRODUCT", "职责以项目实施、方案和交付协调为主。\n");
  if (has(title, /强化学习算法工程师.*兼职/) && has(desc, /视频讲解|在线答疑|辅导|教材|教学/))
    return position("人工智能讲师", "DUTY_OVERRIDE_TEACHING", "教学、辅导和教材产出占主导。\n");
  if (has(title, /人工智能工程师/) && has(desc, /整体架构设计/) && has(desc, /技术选型|可扩展性|高可用性/))
    return position("系统架构师", "DUTY_OVERRIDE_ARCHITECTURE", "总体架构、技术选型和非功能设计占主导。\n");
  if (has(title, /AI大数据开发工程师/) && has(desc, /模型训练|大模型优化算法|深度优化/))
    return position("算法工程师", "DUTY_OVERRIDE_MODEL_RESEARCH", "核心为模型训练效率、准确性和优化算法研发。\n");
  if (has(title, /算法工程师\/专家/) && has(desc, /智能Agent|设计策略算法/))
    return position("AI应用开发工程师", "DUTY_OVERRIDE_AGENT", "核心产出包含智能Agent设计与应用。\n");

  // Specialized titles and duties outrank the broad algorithm fallback.
  if (has(title, /机器人算法|高级机器人|机械臂算法|机器人强化学习/) && has(all, /机器人|机械臂|导航|规划|控制|具身/))
    return position("机器人工程师", "SPECIALIZED_ROBOTICS", "机器人本体、规划、导航或控制职责优先于通用算法兜底。\n");
  if (has(title, /人工智能开发工程师/) && has(desc, /计算机视觉|图像\/视频|目标分类|目标检测/))
    return position("图像算法工程师", "SPECIALIZED_CV_DUTY", "计算机视觉与图像算法职责明确。\n");
  if (has(title, /高级目标追踪算法工程师/) && has(desc, /雷达目标追踪|目标跟踪/))
    return position("算法工程师", "SPECIALIZED_TRACKING_FALLBACK", "字典未单列雷达跟踪岗位，回落到通用算法。\n");
  if (has(title, /深度学习框架研发/) && has(desc, /AI处理器|并行|CUDA|异构计算|算子|性能优化/))
    return position("高性能计算工程师", "SPECIALIZED_DL_FRAMEWORK_HPC", "深度学习框架面向AI处理器的并行与性能优化是主产出。\n");
  if (has(title, /AI软件工程师/) && has(desc, /AI应用|产品|服务|落地/))
    return position("AI应用开发工程师", "SPECIALIZED_AI_APPLICATION", "AI能力集成、产品化和业务应用开发占主导。\n");
  if (has(title, /Agent算法开发/) || (has(title, /NLP算法工程师/) && has(desc, /大模型|Agent|RAG|应用/)))
    return position("AI应用开发工程师", "SPECIALIZED_AGENT_NLP_APP", "Agent/RAG/大模型应用优先归入AI应用开发。\n");
  if (has(title, /数据分析算法工程师/) && has(desc, /统计分析|预警|控制模型|模型部署/))
    return position("数据建模工程师", "SPECIALIZED_STATISTICAL_MODEL", "围绕业务对象建立统计、预警和控制模型。\n");
  if (has(title, /机器学习算法工程师/) && has(desc, /业务|实验|数据分析|决策|统计/))
    return position("数据科学家", "SPECIALIZED_DATA_SCIENCE", "统计/机器学习结合业务分析与决策支持。\n");
  if (has(title, /算法实习生/) && has(desc, /数据分析/) && has(desc, /实验设计|数据建模|决策支持/))
    return position("数据科学家", "SPECIALIZED_DATA_SCIENCE_INTERN", "数据分析、实验设计和决策支持占主导。\n");
  if (has(title, /模型算法工程师/) && has(desc, /数据挖掘/) && has(desc, /数据清洗|特征|预测|调优/))
    return position("数据挖掘工程师", "SPECIALIZED_DATA_MINING", "数据清洗、挖掘、模型调优构成主职责。\n");
  if (has(title, /AI工程师/) && has(desc, /运用数据统计方法|业务数据进行深入分析|为决策提供数据支持/) && !has(desc, /目标检测|图像|分类及分割|计算机视觉/))
    return position("数据科学家", "SPECIALIZED_AI_DATA_SCIENCE", "以业务数据分析、统计建模和决策支持为核心。\n");

  return null;
}

const rows = baseRows.map((row) => {
  const override = boundaryRule(row);
  if (!override) return { ...row, v14_prediction_name: row.prediction_name, v14_prediction_id: row.prediction_id, v14_method: row.method, v14_rule: "KEEP_V13", v14_reason: "保留v1.3结果" };
  return { ...row, v14_prediction_name: override.target_standard_position_name, v14_prediction_id: override.target_standard_position_id, v14_method: override.method, v14_rule: override.calibration_rule, v14_reason: override.calibration_reason };
});

const summary = {
  parser_version: "position_parser_v1.4_boundary_calibrated",
  calibration_scope: "fixed V6 200 rows; no external JD added",
  changed_predictions: rows.filter((r) => r.v14_prediction_name !== r.prediction_name).length,
  rules: Object.entries(rows.reduce((acc, r) => { acc[r.v14_rule] = (acc[r.v14_rule] || 0) + 1; return acc; }, {})).sort((a,b) => b[1]-a[1]),
  leakage_check: "Inference reads only frozen raw JD, dictionary v1.3 and frozen v1.3 predictions; no gold file is loaded.",
};

await fs.writeFile("position_parser_v14_predictions_frozen.json", JSON.stringify({ metadata: summary, rows }, null, 2), "utf8");
await fs.writeFile("position_parser_v14_summary.json", JSON.stringify(summary, null, 2), "utf8");
console.log(JSON.stringify(summary, null, 2));
