// Connects the chat block to the chat API and keeps a conversation list in the browser.
"use strict";

// ---- 1. The chat API (docs/design/api.md) ----
// Runs one turn; `onStep` gets each step as it finishes. Returns the answer event.
async function runTurn(conversation, message, onStep) {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ conversation, message }),
  });
  if (!response.ok) throw new Error(`the server answered ${response.status}`);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) throw new Error("the connection closed before the answer");
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const event of lines.map(line => JSON.parse(line))) {
      if (event.event === "error") throw new Error(event.message);
      if (event.event === "answer") return event;
      onStep(event);
    }
  }
}

// ---- 2. Conversations, kept in localStorage ----
const STORE = "application-review.conversations";
const load = () => { try { return JSON.parse(localStorage.getItem(STORE)) || []; } catch { return []; } };
const save = list => localStorage.setItem(STORE, JSON.stringify(list.slice(0, 50)));
let current = null;  // id of the open conversation, also its id on the server

function setChatting(on) { document.body.classList.toggle("chatting", on); }

// The applicant the conversation is about, in the top bar.
function showApplicant(applicant) {
  document.getElementById("applicant").textContent = applicant
    ? `${applicant.business_name || applicant.farm_id} · ${applicant.farm_id}, ${applicant.pack}`
    : "";
}

// A fresh element per conversation, so the page only shows the one that is open.
function freshChat(id, messages) {
  const old = document.querySelector("portable-chat");
  const chat = document.createElement("portable-chat");
  chat.setAttribute("max-characters", old.getAttribute("max-characters") || "4000");
  old.replaceWith(chat);
  for (const { role, text, steps, answer } of messages) {
    chat.addMessage(role, text, answer ? answerCard(answer, steps) : null);
  }
  showApplicant(messages.at(-1)?.answer.applicant);
  chat.reply = async (history, progress) => {
    setChatting(true);
    const question = history[history.length - 1], steps = [];
    const answer = await runTurn(id, question.text, step => {
      steps.push(step);
      progress(stepText(step));
    });
    messages = [...messages, question, { role: "assistant", text: answer.text, steps, answer }];
    remember(id, messages);
    if (id === current) showApplicant(answer.applicant);
    return { text: answer.text, node: answerCard(answer, steps), suggestions: suggestions(answer) };
  };
  return chat;
}

function remember(id, messages) {
  const list = load().filter(item => item.id !== id);
  list.unshift({ id, title: messages[0].text.slice(0, 60), when: Date.now(), messages });
  save(list);
  renderList();
}

function renderList() {
  const ul = document.getElementById("conversations");
  ul.replaceChildren();
  for (const item of load()) {
    const li = document.createElement("li"), button = document.createElement("button");
    const name = document.createElement("span"), when = document.createElement("span");
    button.type = "button";
    button.setAttribute("aria-current", String(item.id === current));
    name.className = "name"; name.textContent = item.title;
    when.className = "when"; when.textContent = new Date(item.when).toLocaleString();
    button.append(name, when);
    button.addEventListener("click", () => open(item.id));
    li.append(button);
    ul.append(li);
  }
}

function open(id) {
  const item = load().find(entry => entry.id === id);
  current = item ? id : crypto.randomUUID();
  freshChat(current, item ? item.messages : []);
  setChatting(Boolean(item));
  document.body.classList.remove("show-chats");
  closeSource();
  renderList();
}

// ---- 3. Sidebar toggle (side panel on wide screens, overlay on narrow ones) ----
function toggleChats() {
  const narrow = matchMedia("(max-width: 52rem)").matches;
  const cls = narrow ? "show-chats" : "hide-chats";
  document.body.classList.toggle(cls);
  const shown = narrow ? document.body.classList.contains(cls) : !document.body.classList.contains(cls);
  document.getElementById("chats-toggle").setAttribute("aria-expanded", String(shown));
}

document.getElementById("chats-toggle").addEventListener("click", toggleChats);
document.getElementById("new-chat").addEventListener("click", () => open(null));
document.getElementById("prompts").addEventListener("click", event => {
  if (event.target.matches("button")) document.querySelector("portable-chat").send(event.target.textContent);
});
open(null);
