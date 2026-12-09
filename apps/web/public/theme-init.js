// Applies the stored theme before first paint (external file to satisfy the CSP: script-src 'self').
try { var t = localStorage.getItem("qs-theme"); if (t === "light") document.documentElement.setAttribute("data-theme", "light"); } catch (e) { /* storage unavailable */ }
