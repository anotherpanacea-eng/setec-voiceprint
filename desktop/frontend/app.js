const invoke = window.__TAURI__?.core?.invoke;
const open = window.__TAURI__?.dialog?.open;
const byId = id => document.getElementById(id);
const names = {
  voice_distance: "Voice distance",
  punctuation_cadence_audit: "Punctuation cadence",
  voice_fingerprint: "LuAR style comparison",
  surprisal_audit: "Surprisal",
  lapd_audit: "LAPD",
};
const tabs = [...document.querySelectorAll('[role="tab"]')];

function selectTab(active) {
  for (const tab of tabs) {
    const selected = tab === active;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    byId(tab.getAttribute("aria-controls")).hidden = !selected;
  }
  active.focus();
}

tabs.forEach((tab, index) => {
  tab.addEventListener("click", () => selectTab(tab));
  tab.addEventListener("keydown", event => {
    const positions = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 };
    if (!Object.hasOwn(positions, event.key)) return;
    event.preventDefault();
    selectTab(tabs[(positions[event.key] + tabs.length) % tabs.length]);
  });
});

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

function table(title, headings, rows) {
  const wrapper = element("div");
  wrapper.className = "table-wrapper";
  wrapper.tabIndex = 0;
  wrapper.setAttribute("role", "region");
  wrapper.setAttribute("aria-label", title);
  const grid = element("table");
  const head = grid.createTHead().insertRow();
  for (const heading of headings) {
    const cell = element("th", heading);
    cell.scope = "col";
    head.append(cell);
  }
  const body = grid.createTBody();
  for (const [label, ...values] of rows) {
    const row = body.insertRow();
    const key = element("th", label);
    key.scope = "row";
    row.append(key);
    values.forEach((value, index) => {
      const cell = row.insertCell();
      cell.dataset.heading = headings[index + 1];
      cell.textContent = value;
    });
  }
  wrapper.append(grid);
  return wrapper;
}

function list(items) {
  const ul = element("ul");
  for (const item of items) {
    ul.append(element("li", typeof item === "string" ? item : JSON.stringify(item)));
  }
  return ul;
}

// Keep the producer's numerical data, including zeros. Never infer a rating.
function* measurements(values, prefix = "") {
  for (const [key, value] of Object.entries(values)) {
    if (/band$|verdict|^ai_status$|^label$|^is_(ai|human)$/.test(key)) continue;
    if (key === "top_deviations") continue;
    const label = prefix + key.replaceAll("_", " ");
    if (value && typeof value === "object") {
      yield* measurements(value, label + " › ");
    } else if (typeof value === "number" || typeof value === "boolean" || key === "reason" || value === null) {
      yield [label, value === null ? "Unavailable" : String(value)];
    }
  }
}

function resultView({tool, envelope, warnings, claim_license: license, explanation, notes}) {
  const article = element("article");
  article.append(element("h3", names[tool]));
  for (const note of notes) article.append(element("p", note));
  article.append(element("h4", "Measurements"));
  if (envelope.available) {
    const {overall, baseline_comparison, cosine_distribution, ...rest} = envelope.results;
    const rows = [];
    if (envelope.baseline?.n_files != null) rows.push(["Baseline files", envelope.baseline.n_files]);
    if (overall) rows.push(...measurements(overall));
    if (baseline_comparison) {
      const {punctuation_distribution_distance: distance, ...comparison} = baseline_comparison;
      if (distance != null) rows.push(["Punctuation distribution distance", distance]);
      rows.push(...measurements(comparison, "Baseline › "));
    }
    if (cosine_distribution) rows.push(...measurements(cosine_distribution, "Cosine similarity › "));
    rows.push(...measurements(rest));
    article.append(rows.length ? table(names[tool], ["Measure", "Value"], rows)
      : element("p", "No measurements reported."));
  } else {
    article.append(element("p", envelope.reason || "This check is unavailable."));
  }
  article.append(element("h4", "Warnings"), warnings.length ? list(warnings)
    : element("p", "No warnings reported."));
  const limits = element("div");
  limits.className = "license";
  limits.append(element("h4", "Claim License + Caveats"));
  if (license) {
    limits.append(element("strong", "What this supports"), element("p", license.licenses),
      element("strong", "What this cannot establish"), element("p", license.does_not_license));
    if (license.additional_caveats?.length) limits.append(list(license.additional_caveats));
    const details = element("details");
    details.append(element("summary", "Full claim license"),
      element("pre", JSON.stringify(license, null, 2)));
    limits.append(details);
  } else {
    limits.append(element("p", "No claim is licensed."));
  }
  const text = element("div", explanation);
  text.className = "explanation";
  article.append(limits, element("h4", "Plain-Language Explanation"), text);
  return article;
}

function setBusy(busy) {
  for (const fieldset of document.querySelectorAll("fieldset")) fieldset.disabled = busy;
  for (const button of document.querySelectorAll("main button")) button.disabled = busy;
}

for (const button of document.querySelectorAll("[data-choose]")) {
  button.addEventListener("click", async () => {
    const id = button.dataset.choose;
    const directory = id === "baseline" || id === "cache";
    try {
      const filters = ["draft", "target"].includes(id) ? [{name: "Writing", extensions: ["txt", "md"]}] : [];
      const path = await open({directory, multiple: false, filters});
      if (path) {
        byId(id).value = path;
        byId(id).dispatchEvent(new Event("input", {bubbles: true}));
      }
    } catch (error) {
      byId("status").textContent = String(error);
    }
  });
}

for (const id of ["draft", "target"]) {
  byId(id).addEventListener("input", () => {
    byId(id === "draft" ? "target" : "draft").value = byId(id).value;
    byId("workflow-output").replaceChildren();
    byId("single-output").replaceChildren();
  });
}

function connect(formId, outputId, action) {
  const output = byId(outputId);
  const form = byId(formId);
  form.addEventListener("input", () => {
    output.replaceChildren();
    byId("status").textContent = "";
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    output.replaceChildren();
    setBusy(true);
    byId("status").textContent = "Working locally…";
    try {
      await action(output, event.submitter);
      byId("status").textContent = "Finished. See the results below the form.";
    } catch (error) {
      byId("status").textContent = String(error);
    } finally {
      setBusy(false);
    }
  });
}

connect("compare", "workflow-output", async output => {
  const {results} = await invoke("run_first_workflow", {
    draft: byId("draft").value, baselineDir: byId("baseline").value,
    includeLuar: byId("luar").checked, noSpacy: byId("skip").checked,
  });
  output.append(...results.map(resultView));
});

connect("audit", "single-output", async output => {
  const result = await invoke("run_alpha_tool", {tool: byId("tool").value, draft: byId("target").value});
  output.append(resultView(result));
});

connect("suggest", "suggestions", async output => {
  const {recommendations} = await invoke("recommend_tools", {situation: byId("question").value});
  if (!recommendations.length) output.append(element("p", "No local match. Try a question about voice or punctuation."));
  for (const {id, purpose} of recommendations) {
    const comparison = id === "voice_distance" || id === "voice_fingerprint";
    const article = element("article");
    const button = element("button", comparison ? "Open comparison" : "Open single-draft check");
    button.addEventListener("click", () => {
      const input = byId(comparison ? "luar" : "tool");
      if (comparison) input.checked = id === "voice_fingerprint";
      else input.value = id;
      input.dispatchEvent(new Event("input", {bubbles: true}));
      selectTab(byId(comparison ? "first-tab" : "single-tab"));
    });
    article.append(element("h3", names[id]), element("p", purpose), button);
    output.append(article);
  }
});

connect("inventory", "inventory-output", async (output, submitter) => {
  const verify = submitter?.value === "manifest";
  const command = verify ? "verify_model_pack_manifest" : "get_model_pack_status";
  const args = {packDir: byId("cache").value || null};
  if (verify) {
    args.pack = null;
    byId("status").textContent = "Verifying pinned files locally…";
  }
  const result = await invoke(command, args);
  output.replaceChildren(element("p", result.pack_dir));
  const packs = Object.values(result.packs);
  if (verify) {
    output.append(element("strong", result.ok ? "All pinned files verified." : "Some files failed verification."));
  } else {
    const rows = packs.map(pack => [
      [...new Set(pack.files.map(f => f.repo))].join("\n"), pack.approx_size, pack.license,
      pack.available ? "Present · unchecked" : "Missing files",
    ]);
    output.append(table("Local packs", ["Model", "Pack size", "License", "Files"], rows));
  }
  for (const file of packs.flatMap(pack => pack.files)) {
    const status = verify ? (file.ok ? "Pass" : "Fail · " + file.error)
      : (file.present ? "Present" : "Missing");
    const info = element("details");
    info.append(element("summary", status + " · " + file.repo + " / " + file.filename),
      element("p", file.path),
      element("p", (file.custom_code ? "Custom code · " : "") + file.expected_bytes + " bytes expected"),
      element("p", "Expected SHA-256 " + file.sha256));
    if (file.actual_sha256) info.append(element("p", "Actual SHA-256 " + file.actual_sha256));
    const use = element("button", "Use for verification");
    use.addEventListener("click", () => {
      byId("verification").replaceChildren();
      byId("weights").value = file.path;
      byId("digest").value = file.sha256;
      byId("digest").focus();
    });
    info.append(use);
    output.append(info);
  }
});

connect("verify", "verification", async output => {
  const result = await invoke("verify_model_pack_sha256", {
    file: byId("weights").value, expectedSha256: byId("digest").value,
  });
  output.textContent = (result.ok ? "Checksum matches. " : "Checksum mismatch. ")
    + result.bytes + " bytes. SHA-256 " + result.actual_sha256;
});

if (invoke && open) {
  byId("health").textContent = "Checking local Python…";
  try {
    const health = await invoke("get_app_health");
    byId("health").textContent = "Voiceprint " + health.setec_version + " · Python " + health.python;
    setBusy(false);
  } catch (error) {
    byId("health").textContent = String(error);
  }
}
