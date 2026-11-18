// Dynamic sizes and colours (bar widths, legend swatches) are set through the CSSOM after render, because the
// CSP is `style-src 'self'` and forbids inline style attributes in markup (design D14, C6).
export function applyStyles(root) {
  root.querySelectorAll("[data-w]").forEach((el) => { el.style.width = `${Number(el.dataset.w)}%`; });
  root.querySelectorAll("[data-left]").forEach((el) => { el.style.left = `${Number(el.dataset.left)}%`; });
  root.querySelectorAll("[data-bg]").forEach((el) => { el.style.background = el.dataset.bg; });
}
