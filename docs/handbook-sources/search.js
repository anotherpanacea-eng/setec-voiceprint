// Loaded as classic local scripts so that opening index.html needs no server.
const query = document.querySelector("#query");
const matches = document.querySelector("#matches");
const statusLine = document.querySelector('[role="status"]');
const browse = document.querySelector("#browse");
const rows = handbook.flatMap(([id, title, question, paths]) => {
  const url = id + ".html#";
  if (id === "signals") {
    return [[title, url + id, title], ...paths.map(path => [path, url + encodeURIComponent(path), path])];
  }
  return [[title, url + id, [id, title, question, ...paths].join(" ")]];
});

function search() {
  const text = query.value.trim().toLowerCase();
  const terms = text.split(/\s+/);
  browse.hidden = Boolean(text);
  matches.replaceChildren();
  statusLine.textContent = "";
  if (!text) return;
  for (const [title, url, words] of rows) {
    if (!terms.every(term => words.toLowerCase().includes(term))) continue;
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = url;
    link.textContent = title;
    item.append(link);
    matches.append(item);
  }
  statusLine.textContent = matches.childElementCount ? matches.childElementCount + " results" : "No matches. Try fewer words.";
}
document.querySelector("#search").hidden = false;
query.addEventListener("input", search);
window.addEventListener("pageshow", search);
