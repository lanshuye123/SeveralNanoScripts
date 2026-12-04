(function () {
  const root = document.documentElement;
  const button = document.getElementById("doc-theme");

  function currentTheme() {
    return root.dataset.theme === "light" ? "light" : "dark";
  }

  function icon(theme) {
    if (theme === "light") {
      return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"></path></svg>';
    }
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"></path></svg>';
  }

  function render() {
    if (!button) return;
    const theme = currentTheme();
    button.innerHTML = icon(theme);
    button.setAttribute("aria-label", theme === "light" ? "切换到深色主题" : "切换到浅色主题");
    button.title = button.getAttribute("aria-label");
  }

  if (button) {
    button.addEventListener("click", function () {
      const next = currentTheme() === "light" ? "dark" : "light";
      root.dataset.theme = next;
      try {
        localStorage.setItem("workbench-theme", next);
      } catch (error) {
        /* Theme still applies for this page view. */
      }
      render();
    });
  }

  render();
})();
