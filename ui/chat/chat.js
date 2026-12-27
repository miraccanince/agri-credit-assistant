(() => {
"use strict";
const stylesheet = new URL("chat.css", document.currentScript.src).href;
const template = document.createElement("template");
template.innerHTML = `<div class="transcript" role="log" aria-label="Conversation"></div>
<form id="form" class="composer">
          <label for="prompt" class="sr-only">For example: review pack-10</label>
          <textarea id="prompt" rows="1" placeholder="For example: review pack-10" autocomplete="off"></textarea>
          <div class="toolbar">
            <span id="hint" class="hint">Enter to send, Shift+Enter for a new line</span>
            <span id="count" class="count" aria-live="off"></span>
            <button id="run" type="submit" class="send" aria-label="Send">
              <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </button>
          </div>
          <p id="notice" class="notice" role="status"></p>
        </form>`;
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
// ---- Markdown subset: paragraphs, headings, bullet and numbered lists, tables, bold, italic, inline code. ----
function inline(parent, text) {
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|_[^_\s][^_]*_)/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > last) parent.append(text.slice(last, match.index));
    const token = match[0];
    if (token.startsWith("**")) parent.appendChild(el("strong", "", token.slice(2, -2)));
    else if (token.startsWith("`")) parent.appendChild(el("code", "", token.slice(1, -1)));
    else parent.appendChild(el("em", "", token.slice(1, -1)));
    last = match.index + token.length;
  }
  if (last < text.length) parent.append(text.slice(last));
}
const isRow = (line) => /^\s*\|.*\|\s*$/.test(line);
const isRule = (line) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line);
const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((part) => part.trim());

function markdown(text) {
  const root = el("div", "answer");
  const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) { index += 1; continue; }
    const heading = /^(#{1,4})\s+(.*)$/.exec(line);
    if (heading) {
      inline(root.appendChild(el(heading[1].length <= 2 ? "h4" : "h5")), heading[2]);
      index += 1;
    } else if (isRow(line) && index + 1 < lines.length && isRule(lines[index + 1])) {
      const wrap = el("div", "table"), table = el("table"), head = el("tr"), body = el("tbody");
      for (const name of cells(line)) inline(head.appendChild(el("th")), name);
      table.append(el("thead"), body);
      table.tHead.appendChild(head);
      index += 2;
      while (index < lines.length && isRow(lines[index])) {
        const row = el("tr");
        for (const value of cells(lines[index])) inline(row.appendChild(el("td")), value);
        body.appendChild(row);
        index += 1;
      }
      wrap.appendChild(table);
      root.appendChild(wrap);
    } else if (/^\s*([-*•]|\d+[.)])\s+/.test(line)) {
      const ordered = /^\s*\d/.test(line), list = el(ordered ? "ol" : "ul");
      while (index < lines.length && /^\s*([-*•]|\d+[.)])\s+/.test(lines[index])) {
        inline(list.appendChild(el("li")), lines[index].replace(/^\s*([-*•]|\d+[.)])\s+/, ""));
        index += 1;
      }
      root.appendChild(list);
    } else {
      const paragraph = el("p"), parts = [];
      while (index < lines.length && lines[index].trim() && !/^(#{1,4}\s|\s*([-*•]|\d+[.)])\s)/.test(lines[index])
        && !isRow(lines[index])) { parts.push(lines[index]); index += 1; }
      if (!parts.length) { parts.push(line); index += 1; }
      parts.forEach((part, position) => {
        if (position) paragraph.appendChild(el("br"));
        inline(paragraph, part);
      });
      root.appendChild(paragraph);
    }
  }
  return root;
}

class PortableChat extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    const sheet = el("link");
    sheet.rel = "stylesheet";
    sheet.href = stylesheet;
    root.append(sheet, template.content.cloneNode(true));
    this.log = root.querySelector(".transcript");
    this.input = root.querySelector("textarea");
    this.form = root.querySelector("form");
    this.button = root.querySelector(".send");
    this.count = root.querySelector(".count");
    this.history = [];
    this.busy = false;
    this.input.addEventListener("input", () => this.update());
    this.form.addEventListener("submit", event => {
      event.preventDefault();
      this.submit();
    });
    this.input.addEventListener("keydown", event => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
        event.preventDefault();
        this.form.requestSubmit();
      }
    });
  }
  connectedCallback() { this.update(); }
  get limit() {
    const n = Number(this.getAttribute("max-characters"));
    return Number.isSafeInteger(n) && n > 0 ? n : 4000;
  }
  update() {
    this.input.style.height = "auto";
    this.input.style.height = (this.input.scrollHeight + this.input.offsetHeight - this.input.clientHeight) + "px";
    const length = Array.from(this.input.value).length;
    this.count.textContent = length + " / " + this.limit;
    this.count.classList.toggle("over", length > this.limit);
    this.button.disabled = this.busy || !this.input.value.trim() || length > this.limit;
  }
  // `node` replaces the rendered text, for answers with their own layout.
  addMessage(role, text, node = null) {
    if (!["user", "assistant"].includes(role) || typeof text !== "string" || !text.trim()) {
      throw new TypeError("Expected a user or assistant message with non-empty text.");
    }
    const follow = this.log.scrollHeight - this.log.scrollTop - this.log.clientHeight < 80;
    let turn = this.log.lastElementChild;
    if (role === "user" || !turn || turn.querySelector(".assistant")) {
      turn = el("div", "turn");
      this.log.append(turn);
    }
    const message = el("div", role);
    message.setAttribute("aria-label", role === "user" ? "You" : "Assistant");
    if (role === "assistant") message.append(node || markdown(text));
    else message.textContent = text;
    turn.append(message);
    this.history.push({role, text});
    if (follow) this.log.scrollTop = this.log.scrollHeight;
  }
  send(text) {
    this.input.value = text;
    this.update();
    return this.submit();
  }
  // `reply(history, progress)` returns a string or {text, node}; `progress(node)` shows a node
  // under the question until the answer arrives.
  async submit() {
    const text = this.input.value.trim();
    if (this.busy || !text || Array.from(this.input.value).length > this.limit) return;
    const notice = this.shadowRoot.querySelector(".notice");
    if (typeof this.reply !== "function") {
      notice.textContent = "Connect a reply handler to send a message.";
      return;
    }
    this.busy = true;
    this.addMessage("user", text);
    this.input.value = "";
    this.update();
    this.input.focus();
    notice.textContent = "Waiting for a reply…";
    const pending = el("div", "pending");
    this.log.lastElementChild.append(pending);
    const progress = node => {
      pending.append(node);
      this.log.scrollTop = this.log.scrollHeight;
    };
    try {
      const answer = await this.reply(this.history.map(message => ({ ...message })), progress);
      pending.remove();
      if (typeof answer === "string") this.addMessage("assistant", answer);
      else this.addMessage("assistant", answer.text, answer.node);
      notice.textContent = "";
    } catch (error) {
      notice.textContent = `No reply received: ${error.message}`;
    } finally {
      pending.remove();
      this.busy = false;
      this.update();
    }
  }
}
customElements.define("portable-chat", PortableChat);
})();
