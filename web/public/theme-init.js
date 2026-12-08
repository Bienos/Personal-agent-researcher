// Applied before first paint to avoid a theme flash. External file: the CSP allows only same-origin scripts.
try { document.documentElement.dataset.theme = localStorage.getItem("dos-theme") || "dark"; } catch (e) { /* storage blocked */ }
