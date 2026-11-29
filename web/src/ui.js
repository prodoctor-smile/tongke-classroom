export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else if (key === "className") node.className = value;
    else if (key in node && !key.startsWith("aria")) node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child !== undefined && child !== null && child !== false) node.append(child);
  }
  return node;
}

export const button = (text, onclick, primary = false) =>
  h("button", { type: "button", className: primary ? "btn primary" : "btn", onclick }, text);
export const submit = text => h("button", { type: "submit", className: "btn primary" }, text);
export const panel = (...nodes) => h("section", { className: "panel" }, nodes);
export const stack = (...nodes) => h("div", { className: "stack" }, nodes);
export const toolbar = (...nodes) => h("div", { className: "toolbar" }, nodes);
export const tag = (value, neutral = false) => h("span", { className: neutral ? "tag neutral" : "tag" }, value);
export const note = (text, error = false) => h("p", { className: error ? "note error" : "note", role: error ? "alert" : null }, text);
export const empty = text => h("p", { className: "muted" }, text);
export const paragraph = text => h("p", { className: "prose" }, text);
export const field = (label, input) => h("label", { className: "label" }, label, input);
export function input(name, props = {}) {
  const node = h("input", { name, required: true, ...props });
  if (props.value !== undefined) node.defaultValue = node.value;
  return node;
}
let passwordId = 0;
export function passwordField(label, name, props = {}) {
  const id = "password-" + ++passwordId;
  const control = input(name, { ...props, id, type: "password" });
  const toggle = button("显示", () => {
    const visible = control.type === "password";
    control.type = visible ? "text" : "password";
    toggle.textContent = visible ? "隐藏" : "显示";
    toggle.setAttribute("aria-pressed", String(visible));
    toggle.setAttribute("aria-label", (visible ? "隐藏" : "显示") + label);
  });
  toggle.classList.add("password-toggle");
  toggle.setAttribute("aria-controls", id);
  toggle.setAttribute("aria-pressed", "false");
  toggle.setAttribute("aria-label", "显示" + label);
  return h("div", { className: "label" }, h("label", { htmlFor: id }, label),
    h("div", { className: "password-control" }, control, toggle));
}

export const area = (name, value = "", props = {}) =>
  h("textarea", { name, value, required: true, maxLength: 20000, ...props });
export const choice = (name, items, selected, placeholder) => {
  const node = h("select", { name, required: true }, placeholder && h("option", { value: "" }, placeholder),
    items.map(([value, text]) => h("option", { value }, text)));
  if (selected !== undefined) node.value = selected;
  return node;
};
export function checks(title, name, items, selected = []) {
  if (!items.length) return null;
  return h("fieldset", { className: "stack" }, h("legend", {}, title), toolbar(items.map(([value, label]) =>
    h("label", {}, h("input", { type: "checkbox", name, value, checked: selected.includes(value) }), " ", label))));
}

export const list = (items, render, fallback) => items.length
  ? h("ul", { className: "list" }, items.map(item => h("li", {}, render(item)))) : empty(fallback);
export const pair = item => [item.id, item.display_name ?? item.name ?? item.title];
export const values = form => new FormData(form);
export const stamp = value => value ? new Date(value).toLocaleString("zh-CN", { hour12: false }) : "—";
export function localStamp(value) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
}
export const utc = value => value ? new Date(value).toISOString() : null;
export function bytes(value) {
  const unit = [[1e9, "GB"], [1e6, "MB"], [1e3, "KB"]].find(([size]) => value >= size);
  return unit ? (value / unit[0]).toLocaleString("zh-CN", { maximumFractionDigits: 2 }) + " " + unit[1] : value + " B";
}
export function details(title, ...nodes) {
  return h("details", {}, h("summary", {}, title), stack(nodes));
}
export function form(nodes, action, submitLabel, { pendingLabel = "正在保存…" } = {}) {
  const status = h("p", { role: "status", hidden: true });
  const node = h("form", { className: "stack" }, nodes, submitLabel && toolbar(submit(submitLabel)), status);
  node.addEventListener("submit", event => {
    event.preventDefault();
    if (node.dataset.busy) return;
    const data = values(node);
    const active = [...node.elements].filter(control => !control.disabled);
    node.dataset.busy = "true";
    node.setAttribute("aria-busy", "true");
    active.forEach(control => { control.disabled = true; });
    status.hidden = false;
    status.className = "muted";
    status.textContent = pendingLabel;
    Promise.resolve().then(() => action(data, event.submitter)).then(message => {
      status.textContent = message ?? "";
      status.hidden = !message;
    }).catch(error => {
      status.className = "error";
      status.textContent = error.message || "保存失败，请重试。";
    }).finally(() => {
      active.forEach(control => { control.disabled = false; });
      delete node.dataset.busy;
      node.removeAttribute("aria-busy");
    });
  });
  return node;
}

export function reactTo(select, listener) {
  select.addEventListener("change", () => listener(select.value));
  return select;
}
