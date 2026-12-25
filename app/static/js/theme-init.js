// Runs before first paint (classic script, loaded in <head>) so the page never flashes the wrong theme.
(function () {
  try {
    var saved = localStorage.getItem("ib-theme");
    var dark = saved ? saved === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  } catch (e) {
    document.documentElement.dataset.theme = "light";
  }
})();
