// Light / dark switch. The choice is remembered; with no saved choice the system setting wins (see theme-init.js).
const root = document.documentElement;
const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export const currentTheme = () => root.dataset.theme;

export function toggleTheme(origin) {
  const next = currentTheme() === "dark" ? "light" : "dark";
  const apply = () => {
    root.dataset.theme = next;
    try { localStorage.setItem("ib-theme", next); } catch { /* private mode: the choice just isn't remembered */ }
  };
  if (!document.startViewTransition || reduced()) return apply();

  // Circular reveal growing from the button that was clicked.
  const rect = origin.getBoundingClientRect();
  const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
  const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  document.startViewTransition(apply).ready.then(() => root.animate(
    { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
    { duration: 600, easing: "cubic-bezier(.4, 0, .2, 1)", pseudoElement: "::view-transition-new(root)" }));
}
