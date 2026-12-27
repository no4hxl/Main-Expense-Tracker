/**
 * Read a saved theme preference or fall back to the operating system preference.
 *
 * @returns {"light" | "dark"} The theme selected for this browser.
 */
function getInitialTheme() {
  const savedTheme = localStorage.getItem("expense-tracker-theme");
  if (savedTheme === "light" || savedTheme === "dark") {
    return savedTheme;
  }

  return window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

/**
 * Apply the selected theme and synchronize the toggle's accessible state.
 *
 * @param {"light" | "dark"} theme The theme to apply to the document.
 */
function applyTheme(theme) {
  const isDark = theme === "dark";
  document.documentElement.classList.toggle("dark", isDark);

  const toggleButton = document.getElementById("theme-toggle");
  toggleButton.setAttribute("aria-checked", String(isDark));
  const nextThemeLabel = isDark ? "Switch to light mode" : "Switch to dark mode";
  toggleButton.setAttribute("title", nextThemeLabel);
}

/**
 * Switch themes and save the user's choice for subsequent page visits.
 */
function toggleTheme() {
  const nextTheme = document.documentElement.classList.contains("dark")
    ? "light"
    : "dark";
  localStorage.setItem("expense-tracker-theme", nextTheme);
  applyTheme(nextTheme);
}

/**
 * Connect the theme button after the page is ready and apply the initial theme.
 */
function initializeTheme() {
  const toggleButton = document.getElementById("theme-toggle");
  if (!(toggleButton instanceof HTMLButtonElement)) {
    throw new Error("The theme toggle button is missing from the page.");
  }

  applyTheme(getInitialTheme());
  toggleButton.addEventListener("click", toggleTheme);
}

/**
 * Open the native month picker from its adjacent calendar button.
 */
function openMonthPicker() {
  const monthInput = document.getElementById("month-filter");
  if (!(monthInput instanceof HTMLInputElement)) {
    throw new Error("The month filter input is missing from the page.");
  }

  if (typeof monthInput.showPicker === "function") {
    monthInput.showPicker();
  } else {
    monthInput.focus();
  }
}

/**
 * Reveal and connect the calendar button, including after HTMX dashboard swaps.
 */
function initializeMonthPicker() {
  const pickerButton = document.getElementById("month-picker-button");
  if (!(pickerButton instanceof HTMLButtonElement)) {
    return;
  }
  if (pickerButton.dataset.pickerBound === "true") {
    return;
  }

  pickerButton.hidden = false;
  pickerButton.dataset.pickerBound = "true";
  pickerButton.addEventListener("click", openMonthPicker);
}

initializeTheme();
initializeMonthPicker();
document.body.addEventListener("htmx:afterSwap", initializeMonthPicker);
