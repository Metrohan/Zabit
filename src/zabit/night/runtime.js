// A small template runtime: {{ path }} holes, <sc-if>, <sc-for>, on* handlers.
// Written here so the panel needs nothing from the internet and no build step.
"use strict";
(() => {
  const HOLE = /\{\{\s*([\w.]+)\s*\}\}/g;
  const get = (scope, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), scope);
  let translate = (x) => x;
  const words = (x) => { const t = x.trim(); return t ? x.replace(t, () => translate(t)) : x; };

  // "a {{ b }} c" -> a function of the scope. A lone hole keeps its type.
  function compile(text) {
    const only = text.match(/^\{\{\s*([\w.]+)\s*\}\}$/);
    if (only) return (scope) => get(scope, only[1]);
    const parts = text.split(HOLE);
    return (scope) => parts.map((p, i) => (i % 2 ? get(scope, p) ?? "" : words(p))).join("");
  }
  const css = (o) => Object.entries(o).map(([k, v]) => k.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase()) + ":" + v).join(";");
  const EVENTS = { onclick: "click", onmouseenter: "mouseenter", onmouseleave: "mouseleave", onfocus: "focus", onblur: "blur", onload: "load" };

  function bindAttribute(el, name, text) {
    const value = compile(text);
    if (name === "ref") { let done = false; return (scope) => { if (!done) { done = true; value(scope)(el); } }; }
    if (name.startsWith("on")) {
      let handler = null;
      const typed = el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && !["checkbox", "file"].includes(el.type));
      el.addEventListener(name === "onchange" ? (typed ? "input" : "change") : EVENTS[name], (e) => handler && handler(e));
      return (scope) => { handler = value(scope); };
    }
    if (name === "value") return (scope) => { const v = String(value(scope) ?? ""); if (el.value !== v) el.value = v; };
    if (name === "checked") return (scope) => { el.checked = !!value(scope); };
    if (name === "disabled") return (scope) => { el.disabled = !!value(scope); };
    let last;
    if (name === "options") {
      return (scope) => {
        const list = value(scope) || [], key = JSON.stringify(list);
        if (key === last) return;
        last = key;
        el.replaceChildren(...list.map(([v, label]) => new Option(label, v)));
      };
    }
    return (scope) => {
      let v = value(scope);
      if (name === "style" && v && typeof v === "object") v = css(v);
      v = String(v ?? "");
      if (v !== last) { last = v; el.setAttribute(name, v); }
    };
  }

  function build(node) {
    if (node.nodeType === 3) {
      const el = document.createTextNode(""), value = compile(node.data);
      let last;
      return { nodes: [el], update: (scope) => { const v = String(value(scope) ?? ""); if (v !== last) { last = v; el.data = v; } } };
    }
    if (node.nodeType !== 1) return null;
    const tag = node.localName;
    if (tag === "sc-if" || tag === "sc-for") {
      const end = document.createComment(tag), name = node.getAttribute("as");
      const value = compile(node.getAttribute(tag === "sc-if" ? "value" : "list"));
      const live = [];
      return {
        nodes: [end],
        update: (scope) => {
          const v = value(scope), items = tag === "sc-if" ? (v ? [null] : []) : v || [];
          while (live.length > items.length) live.pop().forEach((c) => c.remove());
          items.forEach((item, i) => {
            if (!live[i]) {
              live[i] = buildAll(node.childNodes);
              live[i].forEach((c) => end.before(...c.nodes));
            }
            const inner = name ? Object.assign(Object.create(scope), { [name]: item }) : scope;
            live[i].forEach((c) => c.update(inner));
          });
        },
        clear: () => { while (live.length) live.pop().forEach((c) => c.remove()); },
      };
    }
    const el = node.cloneNode(false), updates = [];
    const children = buildAll(node.childNodes);
    children.forEach((c) => el.append(...c.nodes));
    updates.push((scope) => children.forEach((c) => c.update(scope)));
    // The value goes last: a select cannot take one before its options exist.
    const attrs = [...node.attributes].sort((a, b) => (a.name === "value") - (b.name === "value"));
    for (const { name, value } of attrs) {
      if (value.includes("{{")) { el.removeAttribute(name); updates.push(bindAttribute(el, name, value)); }
      else if (["aria-label", "placeholder"].includes(name)) updates.push(bindAttribute(el, name, value));
    }
    return { nodes: [el], update: (scope) => updates.forEach((u) => u(scope)) };
  }
  function buildAll(list) {
    return [...list].map(build).filter(Boolean).map((c) => ({
      ...c, remove() { if (c.clear) c.clear(); c.nodes.forEach((n) => n.remove()); },
    }));
  }

  // Base class of the panel: state in, page out, one redraw per burst of changes.
  window.TemplatePanel = class {
    setState(change) {
      const next = typeof change === "function" ? change(this.state) : change;
      if (!next) return;
      this.state = { ...this.state, ...next };
      if (this.queued || !this.blocks) return;
      this.queued = true;
      queueMicrotask(() => { this.queued = false; this.render(); });
    }
    mount(template, target) {
      translate = (x) => this.tr(x);
      this.blocks = buildAll(template.content.childNodes);
      this.render();
      this.blocks.forEach((b) => target.append(...b.nodes));
    }
    render() { const scope = this.renderVals(); this.blocks.forEach((b) => b.update(scope)); }
    tr(x) { return x; }
  };
})();
