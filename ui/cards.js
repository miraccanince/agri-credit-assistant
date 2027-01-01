// Builds the answer of a turn from the API's data: a sentence, then the details. Every value is
// inserted as text, never as HTML.
"use strict";

const DOCUMENTS = {
  "application_form.pdf": "Application form",
  "parcel_list.xlsx": "Parcel list",
  "animal_register.xlsx": "Animal register",
  "machinery_list.pdf": "Machinery list",
  "permit.pdf": "Permit",
  "balance_sheet.pdf": "Balance sheet",
  "bank_records.sqlite": "Bank records",
};
// What each finding says; the values are in the order of its sources.
const FINDINGS = {
  hectares: ([form, parcels]) => `The form states ${form} hectares, but the parcel list shows ${parcels}`,
  machinery: ([list, balance]) => `The machinery list totals ${euros(list)}, but the balance sheet shows ${euros(balance)}`,
  animal_count: ([form, register]) => `The form states ${form} animals, but the register shows ${register}`,
  permit: ([registered, allowed]) => `${registered} animals are registered, but the permit allows ${allowed}`,
  undisclosed_loan: loans => loans.length === 1
    ? `Bank loan ${loans[0]} is missing from the form`
    : `Bank loans ${loans.join(", ")} are missing from the form`,
};
const TOOLS = {
  review: "Compared the documents",
  bank_loans: "Read the bank loans",
  farm_facts: "Read the application form",
  kyc_check: "Asked the KYC service",
};
const OUTCOMES = { match: "On the sanctions list", needs_review: "Needs review", no_match: "No match" };
const LOANS = "What bank loans does this farm have?";
const TOPICS = { hectares: "hectares", machinery: "machinery", animal_count: "animal", permit: "permit", undisclosed_loan: "loan" };

function make(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

const words = name => name.replaceAll("_", " ");
const euros = amount => `€${Number(amount).toLocaleString("en")}`;
const count = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;

// The exact place, "parcel_list.xlsx, cell B11, sheet Parcels", and its short label.
function sourceText({ file, ...place }) {
  return [file, ...Object.entries(place).map(([name, value]) => `${name} ${value}`)].join(", ");
}
function sourceLabel({ file, page, cell }) {
  const place = page ? `, page ${page}` : cell ? `, cell ${cell}` : "";
  return (DOCUMENTS[file] || file) + place;
}

// Opens the source in the panel (source.js); the event leaves the chat block's shadow tree.
function sourceButton(source, label = sourceLabel(source)) {
  const button = make("button", "source", label);
  button.type = "button";
  button.title = sourceText(source);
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
    list.append(make("dt", "", value), make("dd", "", sourceButton(source)));
  });
  const difference = data.type === "undisclosed_loan" ? "Missing loans" : "Difference";
  return make("section", "card", make("h4", "", FINDINGS[data.type](data.values)), list,
    make("p", "limits", `${difference} ${data.difference}, tolerance ${data.tolerance}`));
}

function loanCard({ data, sources }) {
  const shown = [["Loan id", data.loan_id], ["Principal", euros(data.principal_eur)], ["Start date", data.start_date]];
  const list = make("dl");
  shown.forEach(([name, value], i) => {  // the sources are in the same order
    list.append(make("dt", "", name), make("dd", "", sourceButton(sources[i], value)));
  });
  return make("section", "card", list);
}

// The register and the sanctions list belong to the KYC service, so those sources are text: only
// the service can open them.
function personCard({ data, sources }) {
  const who = [data.role, data.birth_date && `born ${data.birth_date}`].filter(Boolean).join(", ");
  const list = make("dl");
  for (const { entry_id, name, birth_date, reason } of data.entries) {
    list.append(make("dt", "", `${entry_id}: ${name}, ${birth_date || "no birth date"}`), make("dd", "", reason));
  }
  const reason = data.entries.length ? [] : [make("p", "", data.reason)];
  return make("section", "card", make("h4", "", `${OUTCOMES[data.outcome]}: ${data.name || "unknown applicant"}`),
    make("p", "limits", who), ...reason, list, make("p", "limits", sources.map(sourceText).join("; ")));
}

// Stored values share one card: they are a list of facts, not separate findings.
function valuesCard(rows) {
  const list = make("dl");
  for (const { data, sources } of rows) {
    const name = data.entity === "farms" ? words(data.field) : `${data.key.slice(-1)} ${words(data.field)}`;
    const places = sources.flatMap(source => [" ", sourceButton(source)]);
    list.append(make("dt", "", name), make("dd", "", String(data.value), ...places));
  }
  return make("section", "card", list);
}

// The answer in one or two sentences.
function lead({ intent, rows, completeness, stop_reason, filter, missing, applicant }) {
  const name = applicant && (applicant.business_name || applicant.farm_id);
  if (intent === "findings" || intent === "no_findings") {
    const found = rows.length ? count(rows.length, "issue") : "no issues";
    return completeness === "partial"
      ? `I found ${found} in the application of ${name}, but I could not run every check.`
      : `I compared the documents of ${name} and found ${found}.`;
  }
  if (intent === "values") {
    return rows.every(row => row.kind === "loan")
      ? `I found ${count(rows.length, "bank loan")} for ${name}.`
      : `This is what I found for ${name}.`;
  }
  if (intent === "kyc") {
    const open = rows.filter(row => row.data.outcome !== "no_match").length;
    return open
      ? `The KYC check of ${name} has ${count(open, "point")} for a person to look at.`
      : `The KYC check of ${name} found nobody on the sanctions list.`;
  }
  if (intent === "filtered") return `Showing ${rows.length} of ${filter.of}: ${words(filter.text)}.`;
  if (intent === "no_match") return `The previous result has no ${words(filter.text)}.`;
  if (intent === "nothing_to_filter") return "There is nothing to filter yet. Start with a review.";
  if (missing.length) return `I can't answer that for ${name}, because a value is missing.`;
  if (stop_reason === "out of scope") {
    return "I can't answer that. I compare the documents of an application and look up its values; the decision is yours.";
  }
  if (stop_reason === "refused step" || stop_reason.startsWith("step limit")) {
    return `I couldn't work out an answer to that (${stop_reason}). Try asking it another way.`;
  }
  return `I can't answer that: ${stop_reason}.`;
}

function stepText(step) {
  if (step.kind === "refused") return "A step the model proposed was refused";
  if (step.kind === "filter") return `Filtered the previous result: ${step.rows} of ${step.of}`;
  const name = step.tool === "list_values" ? `Read the ${words(step.params.entity)}` : TOOLS[step.tool] || words(step.tool);
  return `${name}: ${count(step.rows, step.tool === "review" ? "issue" : step.tool === "kyc_check" ? "result" : "row")}`;
}

function answerCard(answer, steps) {
  const root = make("div", "answer", make("p", "lead", lead(answer)));
  if (answer.applicant) root.dataset.pack = answer.applicant.pack;
  const values = answer.rows.filter(row => row.kind === "value");
  if (values.length) root.append(valuesCard(values));
  for (const row of answer.rows) {
    if (row.kind === "finding") root.append(findingCard(row));
    if (row.kind === "loan") root.append(loanCard(row));
    if (row.kind === "person") root.append(personCard(row));
  }
  for (const { check, reason } of answer.skipped) {
    root.append(make("p", "note", `Not checked: ${words(check)} (${reason})`));
  }
  for (const { field, reason, source, file } of answer.missing) {
    root.append(make("p", "note", `Missing ${words(field)}: ${reason} (${source ? sourceText(source) : file})`));
  }
  if (steps.length) {
    const lines = steps.map(step => make("div", "step", stepText(step)));
    root.append(make("details", "steps", make("summary", "", `How I got this (${count(steps.length, "step")})`), ...lines));
  }
  return root;
}

// Questions that fit the answer: filters only for topics it lists, then the bank loans or a review.
function suggestions({ applicant, rows }) {
  if (!applicant) return ["review pack-10"];
  const topics = [...new Set(rows.filter(row => row.kind === "finding").map(row => row.data.type))];
  const filters = topics.length > 1 ? topics.slice(0, 2).map(type => `only the ${TOPICS[type]} ones`) : [];
  const review = filters.length ? [] : [`review ${applicant.pack}`];
  return [...filters, ...(rows.some(row => row.kind === "loan") ? [] : [LOANS]), ...review];
}
