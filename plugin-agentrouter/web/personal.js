/* CPA Personal theme bridge and accessible, themed single-select controls. */
"use strict";

(() => {
  const root = document.documentElement;
  root.dataset.cpaPersonal = "true";
  const tokens = {
    "--bg-secondary": "--personal-page",
    "--bg-primary": "--personal-surface",
    "--text-primary": "--personal-text",
    "--text-secondary": "--personal-muted",
    "--primary-color": "--personal-accent",
    "--border-color": "--personal-border",
    "--floating-surface": "--personal-floating",
  };

  function syncTheme() {
    try {
      if (window.parent === window) return;
      const host = window.parent.document.documentElement;
      root.dataset.theme = host.dataset.theme === "dark" ? "dark" : "white";
      const computed = window.parent.getComputedStyle(host);
      for (const [source, target] of Object.entries(tokens)) {
        const value = computed.getPropertyValue(source).trim();
        if (root.style.getPropertyValue(target) !== value) {
          if (value) root.style.setProperty(target, value);
          else root.style.removeProperty(target);
        }
      }
    } catch {
      // Standalone and cross-origin pages retain their local theme fallback.
    }
  }
  window.CPAPersonal = { syncTheme };

  const controls = new WeakMap();
  let current = null;
  let sequence = 0;

  function closeMenu(focus = false) {
    if (!current) return;
    const { button, menu } = current;
    if (menu.matches(":popover-open")) menu.hidePopover();
    menu.remove();
    button.setAttribute("aria-expanded", "false");
    button.removeAttribute("aria-controls");
    button.removeAttribute("aria-activedescendant");
    current = null;
    if (focus && button.isConnected) button.focus();
  }

  function syncControl(select) {
    const control = controls.get(select);
    if (!control) return;
    const option = select.selectedOptions[0];
    const caption = option?.label || "请选择";
    const signature = JSON.stringify(Array.from(select.options, item => [item.value, item.label, item.disabled]));
    if (control.text.textContent !== caption) control.text.textContent = caption;
    if (control.button.disabled !== select.disabled) control.button.disabled = select.disabled;
    const label = select.getAttribute("aria-label") || select.labels?.[0]?.textContent.trim();
    if (label) control.button.setAttribute("aria-label", `${label} ${option?.label || ""}`);
    if (current?.select === select && (control.signature !== signature || control.value !== select.value)) closeMenu();
    control.signature = signature;
    control.value = select.value;
  }

  function positionMenu() {
    if (!current) return;
    const { button, menu } = current;
    const box = button.getBoundingClientRect();
    const below = window.innerHeight - box.bottom - 12;
    const above = box.top - 12;
    const height = Math.min(288, Math.max(below, above));
    menu.style.maxHeight = `${Math.max(64, height)}px`;
    menu.style.width = `${Math.min(window.innerWidth - 24, Math.max(box.width, 140))}px`;
    menu.style.left = `${Math.max(12, Math.min(box.left, window.innerWidth - menu.offsetWidth - 12))}px`;
    menu.style.top = `${below >= Math.min(288, menu.scrollHeight) || below >= above
      ? box.bottom + 6 : Math.max(12, box.top - menu.offsetHeight - 6)}px`;
  }

  function highlight(index) {
    if (!current) return;
    const enabled = current.options.filter(option => !option.disabled);
    if (!enabled.length) return;
    const next = enabled[Math.max(0, Math.min(index, enabled.length - 1))];
    for (const option of current.options) option.classList.toggle("is-active", option === next);
    current.active = next;
    current.button.setAttribute("aria-activedescendant", next.id);
    next.scrollIntoView({ block: "nearest" });
  }

  function choose(option) {
    const select = current?.select;
    if (!select || !option || option.disabled) return;
    select.value = option.dataset.value;
    closeMenu(true);
    select.dispatchEvent(new Event("input", { bubbles: true }));
    select.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function openMenu(select, button) {
    if (current?.select === select) return closeMenu();
    closeMenu();
    const menu = document.createElement("div");
    menu.className = "personal-select-menu";
    menu.setAttribute("popover", "manual");
    menu.setAttribute("role", "listbox");
    menu.id = `personal-select-menu-${++sequence}`;
    const options = Array.from(select.options, (option, index) => {
      const item = document.createElement("button");
      item.type = "button";
      item.tabIndex = -1;
      item.className = "personal-select-option";
      item.id = `${menu.id}-${index}`;
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", String(option.selected));
      item.disabled = option.disabled || Boolean(option.closest("optgroup")?.disabled);
      item.dataset.value = option.value;
      item.textContent = option.label;
      item.addEventListener("click", () => choose(item));
      menu.append(item);
      return item;
    });
    // Place modal controls in their dialog so they remain interactive under inertness.
    (select.closest("dialog[open]") || document.body).append(menu);
    current = { select, button, menu, options, active: null };
    button.setAttribute("aria-controls", menu.id);
    button.setAttribute("aria-expanded", "true");
    menu.showPopover();
    positionMenu();
    const selected = options.find(option => option.getAttribute("aria-selected") === "true");
    highlight(Math.max(0, options.filter(option => !option.disabled).indexOf(selected)));
  }

  function enhance(select) {
    if (select.multiple || select.size > 1 || controls.has(select)) return;
    const wrapper = document.createElement("span");
    wrapper.className = "personal-select";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "personal-select-button";
    button.setAttribute("role", "combobox");
    button.setAttribute("aria-haspopup", "listbox");
    button.setAttribute("aria-expanded", "false");
    const text = document.createElement("span");
    text.className = "personal-select-text";
    const caret = document.createElement("span");
    caret.className = "personal-select-caret";
    caret.setAttribute("aria-hidden", "true");
    button.append(text, caret);
    select.before(wrapper);
    wrapper.append(select, button);
    select.classList.add("personal-select-native");
    select.setAttribute("aria-hidden", "true");
    select.tabIndex = -1;
    controls.set(select, { button, text });
    syncControl(select);
    select.addEventListener("change", () => syncControl(select));
    button.addEventListener("click", () => openMenu(select, button));
    button.addEventListener("keydown", event => {
      const keys = ["ArrowDown", "ArrowUp", "Home", "End", "Enter", " ", "Escape", "Tab"];
      if (!keys.includes(event.key)) return;
      if (event.key === "Tab") return closeMenu();
      if (event.key === "Escape") {
        if (current?.select === select) {
          event.preventDefault();
          event.stopPropagation();
          closeMenu(true);
        }
        return;
      }
      event.preventDefault();
      if (current?.select !== select) return openMenu(select, button);
      if (event.key === "Enter" || event.key === " ") return choose(current.active);
      const enabled = current.options.filter(option => !option.disabled);
      const index = enabled.indexOf(current.active);
      highlight(event.key === "Home" ? 0 : event.key === "End" ? enabled.length - 1
        : index + (event.key === "ArrowUp" ? -1 : 1));
    });
  }

  function start() {
    syncTheme();
    document.querySelectorAll("select").forEach(enhance);
    const observer = new MutationObserver(records => {
      const changed = new Set();
      for (const record of records) {
        const select = record.target instanceof Element && record.target.closest("select");
        if (select) changed.add(select);
        for (const node of record.addedNodes) {
          if (!(node instanceof Element)) continue;
          if (node.matches("select")) enhance(node);
          node.querySelectorAll("select").forEach(enhance);
        }
      }
      changed.forEach(syncControl);
      document.querySelectorAll("select").forEach(syncControl);
    });
    observer.observe(document.body, { childList: true, subtree: true, attributes: true,
      attributeFilter: ["disabled", "selected"] });
    document.addEventListener("pointerdown", event => {
      if (current && !current.menu.contains(event.target) && !current.button.contains(event.target)) closeMenu();
    });
    document.addEventListener("close", () => closeMenu(), true);
    document.addEventListener("cancel", () => closeMenu(), true);
    window.addEventListener("resize", positionMenu);
    window.addEventListener("scroll", event => {
      if (current && !current.menu.contains(event.target)) positionMenu();
    }, true);
  }
  document.addEventListener("DOMContentLoaded", start);
})();
