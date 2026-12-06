// Runs synchronously in <head>, before first paint, so the page never flashes
// the wrong theme. A stored choice wins; otherwise follow the OS setting.
(function () {
  var stored = null;
  try { stored = localStorage.getItem("wizard-appearance"); } catch (e) { /* storage blocked */ }
  var dark = stored ? stored === "dark"
    : !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
})();
