// Builds the answer of a turn from the API's data. Every value is inserted as text, never as HTML.
"use strict";

const FINDINGS = {
  hectares: "Stated hectares differ from the parcel list",
  machinery: "Machinery total differs from the balance sheet",
  animal_count: "Stated animals differ from the animal register",
  permit: "More animals registered than the permit allows",
  undisclosed_loan: "Bank loan missing from the application form",
};
const TOOLS = {
  review: "Ran the rule checks",
  bank_loans: "Read the bank loans",
  farm_facts: "Read the application form",
};

function make(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

const words = name => name.replaceAll("_", " ");
const count = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;

// "parcel_list.xlsx, cell B11, sheet Parcels"
function sourceText({ file, ...place }) {
  return [file, ...Object.entries(place).map(([name, value]) => `${name} ${value}`)].join(", ");
}

// Opens the source in the panel (source.js); the event leaves the chat block's shadow tree.
function sourceLine(source) {
  const button = make("button", "source", sourceText(source));
  button.type = "button";
  button.addEventListener("click", () => {
    const pack = button.closest(".answer").dataset.pack;
    button.dispatchEvent(new CustomEvent("open-source", { bubbles: true, composed: true, detail: { pack, source } }));
  });
  return button;
}

function findingCard({ data, sources }) {
  const list = make("dl");
  // One source per value; a missing loan also cites the table that should have listed it.
  sources.forEach((source, i) => {
    const value = i < data.values.length ? String(data.values[i]) : "not listed";
    list.append(make("dt", "", value), make("dd", "", sourceLine(source)));
  });
  const card = make("section", "card", make("h4", "", FINDINGS[data.type] || words(data.type)), list);
  const difference = data.type === "undisclosed_loan" ? "Missing loans" : "Difference";
  card.append(make("p", "limits", `${difference} ${data.difference}, tolerance ${data.tolerance}`));
  return card;
}

function loanCard({ data, sources }) {
  const list = make("dl");
  Object.entries(data).forEach(([name, value], i) => {
    list.append(make("dt", "", `${words(name)} ${value}`), make("dd", "", sourceLine(sources[i])));
  });
  return make("section", "card", make("h4", "", "Bank loan"), list);
}

// Stored values share one card: they are a list of facts, not separate findings.
function valuesCard(rows) {
  const list = make("dl");
  for (const { data, sources } of rows) {
    const name = data.entity === "farms" ? words(data.field) : `${data.key.slice(-1)} ${words(data.field)}`;
    list.append(make("dt", "", `${name}: ${data.value}`), make("dd", "", ...sources.map(sourceLine)));
  }
  return make("section", "card", list);
}

function summary({ intent, rows, completeness, stop_reason, filter }) {
  if (intent === "findings") {
    const found = count(rows.length, "finding");
    return completeness === "partial" ? `Review incomplete: ${found}, and some checks could not run` : `Review complete: ${found}`;
  }
  if (intent === "no_findings") return "Review complete: no findings";
  if (intent === "values") return count(rows.length, rows[0].kind === "loan" ? "bank loan" : "value");
  if (intent === "filtered") return `${filter.text}: ${rows.length} of ${filter.of}`;
  if (intent === "no_match") return `No ${filter.text} in the previous result`;
  if (intent === "nothing_to_filter") return "There is no previous result to filter";
  return `Cannot answer: ${stop_reason}`;
}

function stepText(step) {
  if (step.kind === "refused") return "A step the model proposed was refused";
  if (step.kind === "filter") return `Filtered the previous result: ${step.rows} of ${step.of}`;
  const name = step.tool === "list_values" ? `Read the ${words(step.params.entity)}` : TOOLS[step.tool] || words(step.tool);
  return `${name}: ${count(step.rows, step.tool === "review" ? "finding" : "row")}`;
}

const stepLine = step => make("div", "step", stepText(step));

function answerCard(answer, steps) {
  const root = make("div", "answer");
  if (steps.length) {
    root.append(make("details", "steps", make("summary", "", count(steps.length, "step")), ...steps.map(stepLine)));
  }
  if (answer.applicant) {
    const { business_name, farm_id, pack } = answer.applicant;
    root.dataset.pack = pack;
    root.append(make("p", "applicant", business_name || farm_id, make("span", "", ` ${farm_id}, ${pack}`)));
  }
  root.append(make("p", "summary", summary(answer)));
  const values = answer.rows.filter(row => row.kind === "value");
  if (values.length) root.append(valuesCard(values));
  for (const row of answer.rows) {
    if (row.kind === "finding") root.append(findingCard(row));
    if (row.kind === "loan") root.append(loanCard(row));
  }
  for (const { check, reason } of answer.skipped) {
    root.append(make("p", "note", `Not checked: ${words(check)} (${reason})`));
  }
  for (const { field, reason, source, file } of answer.missing) {
    root.append(make("p", "note", `Missing ${words(field)}: ${reason} (${source ? sourceText(source) : file})`));
  }
  return root;
}
