// Reports to the demo that its app loaded and, every 30 seconds, whether the visitor used it
// (dev/demo.md, Usage stats). It sends only the kind, never a position, a key or a text.
(function () {
  "use strict";
  var TICK_MS = 30000;
  var EVENTS = ["pointerdown", "keydown", "wheel", "scroll"];
  var used = false;

  function report(kind) {
    try {
      fetch("/demo/activity?kind=" + kind, { method: "POST", credentials: "same-origin" }).catch(
        function () {},
      );
    } catch (error) {}
  }

  function mark() {
    used = true;
  }

  EVENTS.forEach(function (name) {
    document.addEventListener(name, mark, { capture: true, passive: true });
  });

  report("load");
  setInterval(function () {
    if (used && document.visibilityState === "visible") {
      report("active");
    }
    used = false;
  }, TICK_MS);
})();
