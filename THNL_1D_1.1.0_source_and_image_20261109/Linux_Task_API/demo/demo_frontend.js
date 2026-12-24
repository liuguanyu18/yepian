const TERMINAL = new Set(["completed", "failed", "stopped"]);
const STATUS_LABELS = {
  created: "已创建",
  running: "运行中",
  completed: "已完成",
  failed: "失败",
  stopped: "已停止",
};
const PHASE_LABELS = {
  starting: "准备运行",
  task_parse: "解析设计任务",
  initialize: "生成初始推荐批次",
  surrogate: "更新 Belief",
  acquire: "生成下一推荐批次",
  evaluate: "评估计算",
  stop: "判断停止条件",
  completed: "已完成",
  failed: "失败",
  stopped: "已停止",
};
const EVALUATION_LABELS = {
  not_started: "尚未开始评估",
  pending: "等待评估",
  running: "正在评估",
  completed: "本次评估已完成",
  failed: "本次评估失败",
};

const $ = (id) => document.getElementById(id);
const state = {
  baseUrl: "",
  runId: null,
  timer: null,
  versions: {},
};

function api(path) {
  return `${state.baseUrl}${path}`;
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);
  return response.json();
}

function setMessage(text, isError = false) {
  const el = $("message");
  el.textContent = text || "";
  el.className = isError ? "message error" : "message";
}

function stringifyCell(value) {
  if (value === null || value === undefined) return "";
  return typeof value === "object" ? JSON.stringify(value, null, 0) : String(value);
}

function renderTable(containerId, columns, rows, labels = {}) {
  const container = $(containerId);
  container.innerHTML = "";
  if (!rows.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "暂无数据";
    container.appendChild(empty);
    return;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const head = document.createElement("tr");
  columns.forEach((column) => {
    const th = document.createElement("th");
    th.textContent = labels[column] || column;
    head.appendChild(th);
  });
  thead.appendChild(head);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  rows.forEach((row) => {
    const tr = document.createElement("tr");
    columns.forEach((column) => {
      const td = document.createElement("td");
      td.textContent = stringifyCell(row[column]);
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  container.appendChild(table);
}

function renderObject(containerId, value) {
  const container = $(containerId);
  container.innerHTML = "";
  if (!value || (typeof value === "object" && !Array.isArray(value) && !Object.keys(value).length)) {
    container.className = "empty";
    container.textContent = "暂无数据";
    return;
  }

  container.className = "";
  if (Array.isArray(value)) {
    const list = document.createElement("ul");
    list.className = "plain-list";
    value.forEach((item) => {
      const li = document.createElement("li");
      li.textContent = stringifyCell(item);
      list.appendChild(li);
    });
    container.appendChild(list);
    return;
  }

  if (typeof value !== "object") {
    container.textContent = String(value);
    return;
  }

  const rows = Object.entries(value).map(([key, item]) => ({ key, value: stringifyCell(item) }));
  const table = document.createElement("table");
  const tbody = document.createElement("tbody");
  rows.forEach((row) => {
    const tr = document.createElement("tr");
    const key = document.createElement("td");
    const valueCell = document.createElement("td");
    key.textContent = row.key;
    valueCell.textContent = row.value;
    tr.appendChild(key);
    tr.appendChild(valueCell);
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  container.appendChild(table);
}

function renderList(containerId, items) {
  const container = $(containerId);
  container.innerHTML = "";
  if (!items || !items.length) {
    container.className = "empty";
    container.textContent = "暂无数据";
    return;
  }
  container.className = "";
  const list = document.createElement("ul");
  list.className = "plain-list";
  items.forEach((item) => {
    const li = document.createElement("li");
    li.textContent = stringifyCell(item);
    list.appendChild(li);
  });
  container.appendChild(list);
}

function composeInputText() {
  return [
    "指定的固定值：",
    $("fixedValues").value.trim(),
    "",
    "次优的待推荐参数：",
    $("secondaryParameters").value.trim(),
    "",
    "待智能推荐的参数：",
    $("intelligentParameters").value.trim(),
    "",
    "判定条件：",
    $("conditions").value.trim(),
  ].join("\n").trim();
}

function refreshInputPreview() {
  $("inputPreview").textContent = composeInputText();
}

function candidateParameterRows(value) {
  if (!Array.isArray(value)) return [];
  return value.map((item, index) => {
    if (typeof item === "object" && item !== null) return { index: index + 1, ...item };
    return { index: index + 1, parameter: item };
  });
}

function objectiveItems(value) {
  if (!value || typeof value !== "object") return [];
  const rules = Array.isArray(value.rules) ? value.rules : [];
  return rules.length ? rules : Object.entries(value).map(([key, item]) => `${key}: ${stringifyCell(item)}`);
}

async function refreshTaskSpec() {
  if (!state.runId) return;
  const data = await requestJson(api(`/api/v1/tasks/${state.runId}/task-spec`));
  if (!data.ready) {
    $("taskSummary").className = "empty";
    $("taskSummary").textContent = "任务仍在解析中";
    return;
  }

  $("taskSummary").className = "";
  const summaryLines = [];
  if (data.algorithm_task_id) summaryLines.push(`算法任务 ID：${data.algorithm_task_id}`);
  summaryLines.push(data.input_summary || "已完成任务解析");
  $("taskSummary").textContent = summaryLines.join("\n");
  $("taskSummary").style.whiteSpace = "pre-line";
  renderObject("fixedInput", data.fixed_input);

  const parameterRows = candidateParameterRows(data.candidate_parameters);
  if (parameterRows.length) {
    $("candidateParameters").className = "";
    const columns = [...new Set(parameterRows.flatMap((row) => Object.keys(row)))];
    renderTable("candidateParameters", columns, parameterRows, { index: "序号", parameter: "参数" });
  } else {
    renderList("candidateParameters", []);
  }

  renderList("objectiveRules", objectiveItems(data.objective));
  const unresolved = data.unresolved_items || [];
  $("unresolvedBox").style.display = unresolved.length ? "block" : "none";
  renderList("unresolvedItems", unresolved);
}

async function refreshProposals() {
  if (!state.runId) return;
  const data = await requestJson(api(`/api/v1/tasks/${state.runId}/proposals`));
  const columns = ["sequence", "round_index", "candidate_id", "reason", ...data.parameter_columns];
  const rows = data.items.map((item) => ({
    sequence: item.sequence,
    round_index: item.round_index,
    candidate_id: item.candidate_id,
    reason: item.reason,
    ...item.flat_parameters,
  }));
  renderTable("proposalTable", columns, rows, {
    sequence: "序号",
    round_index: "轮次",
    candidate_id: "推荐批次 ID",
    reason: "推荐理由",
  });
}

async function refreshCandidatePoints() {
  if (!state.runId) return;
  const data = await requestJson(api(`/api/v1/tasks/${state.runId}/candidate-points?offset=0&limit=1000`));
  const columns = ["sequence", "round_index", "candidate_id", ...data.columns];
  const rows = data.rows.map((item, index) => ({
    sequence: index + 1,
    round_index: item.round_index,
    candidate_id: item.candidate_id,
    ...item.values,
  }));
  renderTable("candidatePointTable", columns, rows, {
    sequence: "序号",
    round_index: "轮次",
    candidate_id: "推荐批次 ID",
    point_index: "候选点序号",
  });
}

async function refreshEvaluations() {
  if (!state.runId) return;
  const data = await requestJson(api(`/api/v1/tasks/${state.runId}/evaluations?offset=0&limit=1000`));
  const resultColumns = data.columns.filter((column) =>
    column === "point_index" ||
    column.startsWith("output.") ||
    ["message", "passed", "validation_failed_fields"].includes(column)
  );
  const columns = ["sequence", "round_index", "candidate_id", ...resultColumns];
  const rows = data.rows.map((item, index) => ({
    sequence: index + 1,
    round_index: item.round_index,
    candidate_id: item.candidate_id,
    ...Object.fromEntries(resultColumns.map((column) => [column, item.values?.[column]])),
  }));
  renderTable("evaluationTable", columns, rows, {
    sequence: "序号",
    round_index: "轮次",
    candidate_id: "推荐批次 ID",
    point_index: "候选点序号",
    passed: "判定通过",
    validation_failed_fields: "未通过项",
    message: "计算状态",
  });
}

async function refreshBelief() {
  if (!state.runId) return;
  const data = await requestJson(api(`/api/v1/tasks/${state.runId}/belief`));
  $("belief").textContent = data.content || "暂无内容";
}

function addResultMetric(label, value) {
  const box = document.createElement("div");
  box.className = "metric";
  const title = document.createElement("span");
  title.textContent = label;
  const strong = document.createElement("strong");
  strong.textContent = value ?? "-";
  box.appendChild(title);
  box.appendChild(strong);
  $("resultSummary").appendChild(box);
}

async function refreshResult() {
  if (!state.runId) return;
  const data = await requestJson(api(`/api/v1/tasks/${state.runId}/result`));
  $("resultSummary").innerHTML = "";
  if (!data.ready) {
    addResultMetric("结果状态", "尚未完成");
    renderTable("finalTable", [], []);
    return;
  }

  const result = data.result || {};
  const summary = result.summary || {};
  const stop = result.stop || {};
  addResultMetric("结果状态", result.status || "completed");
  addResultMetric("停止原因", stop.reason || "-");
  addResultMetric("评估结果数", summary.observation_count ?? "-");
  addResultMetric("可行结果数", summary.feasible_count ?? data.feasible_rows.length);

  const columns = ["sequence", "candidate_id", ...data.columns];
  const rows = data.feasible_rows.map((item, index) => ({
    sequence: index + 1,
    candidate_id: item.candidate_id,
    ...(item.values || {}),
  }));
  renderTable("finalTable", columns, rows, {
    sequence: "序号",
    candidate_id: "推荐批次 ID",
    passed: "判定通过",
    validation_failed_fields: "未通过项",
    message: "计算状态",
  });
}

function renderProgress(progress) {
  const counts = progress.counts || {};
  $("runId").textContent = progress.run_id || "-";
  $("status").textContent = STATUS_LABELS[progress.status] || progress.status || "-";
  $("phase").textContent = PHASE_LABELS[progress.phase] || progress.phase || "-";
  $("round").textContent = progress.round_index ?? "-";
  $("proposalCount").textContent = counts.proposal_count ?? 0;
  $("feasibleCount").textContent = counts.feasible_result_count ?? 0;

  $("countSummary").className = "";
  $("countSummary").textContent = [
    `已完成评估批次：${counts.evaluated_round_count ?? 0}`,
    `返回结果：${counts.result_row_count ?? 0}`,
    `计算成功：${counts.successful_result_count ?? 0}`,
    `计算失败：${counts.failed_result_count ?? 0}`,
  ].join("\n");
  $("countSummary").style.whiteSpace = "pre-line";

  const evaluation = progress.current_evaluation || {};
  const lines = [EVALUATION_LABELS[evaluation.state] || evaluation.state || "尚未开始评估"];
  if (evaluation.candidate_id) lines.push(`当前推荐批次：${evaluation.candidate_id}`);
  if (evaluation.result_count !== undefined) lines.push(`返回结果：${evaluation.result_count}`);
  if (evaluation.feasible_result_count !== undefined) lines.push(`可行结果：${evaluation.feasible_result_count}`);
  if (evaluation.error) lines.push(`错误：${evaluation.error}`);
  $("evaluationState").className = "";
  $("evaluationState").textContent = lines.join("\n");
  $("evaluationState").style.whiteSpace = "pre-line";
}

async function pollOnce() {
  if (!state.runId) return;
  const progress = await requestJson(api(`/api/v1/tasks/${state.runId}/progress`));
  renderProgress(progress);

  const versions = progress.resource_versions || {};
  if (versions.task && versions.task !== state.versions.task) await refreshTaskSpec();
  if (versions.proposals !== state.versions.proposals) await refreshProposals();
  if (versions.evaluations !== state.versions.evaluations) {
    await refreshCandidatePoints();
    await refreshEvaluations();
  }
  if (versions.belief !== state.versions.belief) await refreshBelief();
  if (versions.result !== state.versions.result && progress.result_ready) await refreshResult();
  state.versions = { ...versions };

  if (TERMINAL.has(progress.status)) {
    if (state.timer) clearInterval(state.timer);
    state.timer = null;
    $("startBtn").disabled = false;
    $("stopBtn").disabled = true;
    if (progress.result_ready) await refreshResult();
  }
}

async function startTask() {
  try {
    setMessage("");
    state.baseUrl = $("baseUrl").value.trim().replace(/\/$/, "");
    const inputText = composeInputText();
    if (!state.baseUrl) throw new Error("请填写 API 地址");
    if (!$("fixedValues").value.trim()) throw new Error("请填写指定的固定值");
    if (!$("intelligentParameters").value.trim()) throw new Error("请填写待智能推荐的参数");
    if (!$("secondaryParameters").value.trim()) throw new Error("请填写次优的待推荐参数");
    if (!$("conditions").value.trim()) throw new Error("请填写判定条件");

    if (state.timer) clearInterval(state.timer);
    const created = await requestJson(api("/api/v1/tasks"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ input_text: inputText }),
    });
    state.runId = created.run_id;
    state.versions = {};
    $("startBtn").disabled = true;
    $("stopBtn").disabled = false;
    setMessage(`任务已启动：${state.runId}`);
    await pollOnce();
    if (!state.timer) {
      state.timer = setInterval(() => pollOnce().catch((error) => setMessage(error.message, true)), 2000);
    }
  } catch (error) {
    setMessage(error.message, true);
  }
}

async function stopTask() {
  if (!state.runId) return;
  try {
    await requestJson(api(`/api/v1/tasks/${state.runId}/stop`), { method: "POST" });
    await pollOnce();
    setMessage("任务已停止");
  } catch (error) {
    setMessage(error.message, true);
  }
}

["fixedValues", "secondaryParameters", "intelligentParameters", "conditions"].forEach((id) => {
  $(id).addEventListener("input", refreshInputPreview);
});
$("startBtn").addEventListener("click", startTask);
$("stopBtn").addEventListener("click", stopTask);
refreshInputPreview();
