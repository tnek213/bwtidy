(function () {
  "use strict";
  var form = document.querySelector('form[action="/demo/start"]');
  if (!form) {
    return;
  }

  var RETRY_SECONDS = 20;
  var LIMIT_MS = 15 * 60 * 1000;
  var KEY = "demo-started";
  var button = form.querySelector('button[type="submit"]');
  var status = document.getElementById("start-status");
  var retry = document.getElementById("start-retry");
  var retryField = document.createElement("input");
  retryField.type = "hidden";
  retryField.name = "retry";
  retryField.value = "1";
  var started = 0;
  var timer;

  function clearCountdown() {
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", countdown);
    retry.textContent = "";
  }

  function stop() {
    clearCountdown();
    started = 0;
    sessionStorage.removeItem(KEY);
  }

  form.addEventListener("submit", function () {
    clearCountdown();
    button.disabled = true;
    button.textContent = "Starting your demo";
    status.textContent = "This takes about half a minute. Keep this tab open.";
    if (started) {
      form.appendChild(retryField);
    } else {
      retryField.remove();
      started = Date.now();
      try {
        sessionStorage.setItem(KEY, String(started));
      } catch (error) {
        // With storage blocked the form still posts, without automatic retries.
      }
    }
  });

  // Back can restore the page with the submit button still disabled.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) {
      clearCountdown();
      started = 0;
      button.disabled = false;
      button.textContent = "Start demo";
      status.textContent = "";
    }
  });

  try {
    if (location.search !== "?note=full" && location.search !== "?note=free") {
      sessionStorage.removeItem(KEY);
      return;
    }
    started = Number(sessionStorage.getItem(KEY));
  } catch (error) {
    return;
  }
  if (!started || started > Date.now()) {
    started = 0;
    return;
  }

  var remaining = RETRY_SECONDS;
  var message = document.createElement("span");
  var cancel = document.createElement("button");
  cancel.type = "button";
  cancel.textContent = "Stop trying";
  cancel.addEventListener("click", stop);
  retry.appendChild(message);
  retry.appendChild(cancel);

  function countdown() {
    clearTimeout(timer);
    if (Date.now() - started >= LIMIT_MS) {
      stop();
      status.textContent = "Try again in a few minutes.";
      return;
    }
    if (document.visibilityState === "hidden") {
      return;
    }
    if (!remaining) {
      button.click();
      return;
    }
    var wait = remaining === 1 ? "1 second" : remaining + " seconds";
    message.textContent = "The demo tries again in " + wait + ". Keep this tab open.";
    timer = setTimeout(function () {
      remaining -= 1;
      countdown();
    }, 1000);
  }

  document.addEventListener("visibilitychange", countdown);
  countdown();
})();
