// Sign-in page: the button goes to Auth0 through /auth/start. This script shows why a previous attempt came back.
import { toggleTheme } from "./theme.js";

const $ = (id) => document.getElementById(id);
$("theme").addEventListener("click", (event) => toggleTheme(event.currentTarget));

const MESSAGES = {
  cancelled: "Sign-in was cancelled. Choose an account to continue.",
  expired: "That sign-in took too long or was opened in another tab. Please try again.",
  failed: "Sign-in did not complete. Please try again; if it keeps failing, the server's Auth0 settings need checking.",
};
const reason = new URLSearchParams(location.search).get("error");
if (reason && MESSAGES[reason]) {
  $("error").textContent = MESSAGES[reason];
  $("error").hidden = false;
  history.replaceState(null, "", "/login");
}

$("submit").addEventListener("click", () => {
  $("submit").classList.add("is-busy");
  $("submit-label").textContent = "Opening sign-in";
});
