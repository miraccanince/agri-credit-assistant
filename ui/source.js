// The source panel: the document behind a value, with that value highlighted.
"use strict";

const panel = document.getElementById("source-panel");
let opened = null;  // the latest request, so a slow answer cannot replace a newer one

function closeSource() {
  opened = null;
  panel.hidden = true;
  document.body.classList.remove("show-source");
}

async function openSource({ pack, source }) {
  const request = opened = {};
  const view = document.getElementById("source-view"), title = document.getElementById("source-title");
  title.textContent = source.file;
  document.getElementById("source-place").textContent = `${pack}: ${sourceText(source)}`;
  view.replaceChildren();
  panel.hidden = false;
  document.body.classList.add("show-source");
  title.focus();
  let shown;
  try {
    const response = await fetch("/api/source", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pack, source }),
    });
    if (!response.ok) throw new Error(response.status);
    shown = await response.json();
  } catch {
    if (request === opened) view.textContent = "This source could not be opened.";
    return;
  }
  if (request !== opened) return;
  view.append(shown.kind === "page" ? pageView(pack, source, shown) : sheetView(shown));
  view.querySelector(".mark").scrollIntoView({ block: "center" });
}

function pageView(pack, { file, page }, { width, height, box: [x0, top, x1, bottom] }) {
  const image = make("img"), mark = make("div", "mark");
  image.src = `/api/page?${new URLSearchParams({ pack, file, page })}`;
  image.alt = `${file}, page ${page}`;
  image.width = width;  // reserves the space, so the mark can be scrolled to before it loads
  image.height = height;
  image.style.height = "auto";
  mark.style.left = `${100 * x0 / width}%`;
  mark.style.top = `${100 * top / height}%`;
  mark.style.width = `${100 * (x1 - x0) / width}%`;
  mark.style.height = `${100 * (bottom - top) / height}%`;
  return make("div", "page", image, mark);
}

function sheetView({ columns, rows, mark }) {
  const table = make("table", "", make("tr", "", make("th"), ...columns.map(name => make("th", "", name))));
  rows.forEach(({ label, cells }, r) => {
    const values = cells.map((value, c) => make("td", r === mark[0] && c === mark[1] ? "mark" : "", value));
    table.append(make("tr", "", make("th", "", label), ...values));
  });
  return make("div", "sheet", table);
}

document.addEventListener("open-source", event => openSource(event.detail));
document.getElementById("source-close").addEventListener("click", closeSource);
document.addEventListener("keydown", event => { if (event.key === "Escape") closeSource(); });
