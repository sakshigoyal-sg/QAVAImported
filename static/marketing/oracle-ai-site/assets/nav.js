/**
 * Grouped navigation: mobile panel toggle + dropdown groups.
 *
 * Desktop opens a group on hover (CSS alone), so this file only does the
 * work hover cannot: keyboard access, touch devices where hover is a lie,
 * and the mobile panel. Every dropdown item is a real link in the DOM, so a
 * failed script still leaves the nav reachable.
 */
(function () {
  "use strict";

  function ready(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  ready(function () {
    var nav = document.querySelector(".nav");
    if (!nav) return;

    var burger = nav.querySelector("[data-nav-burger]");
    var groups = Array.prototype.slice.call(nav.querySelectorAll("[data-nav-group]"));

    function closeGroups(except) {
      groups.forEach(function (g) {
        if (g === except) return;
        g.classList.remove("open");
        var btn = g.querySelector(".nav-group-btn");
        if (btn) btn.setAttribute("aria-expanded", "false");
      });
    }

    groups.forEach(function (group) {
      var btn = group.querySelector(".nav-group-btn");
      if (!btn) return;
      btn.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        var willOpen = !group.classList.contains("open");
        closeGroups(group);
        group.classList.toggle("open", willOpen);
        // Closing via click while the pointer is still on the button would
        // otherwise be immediately overridden by the CSS :hover rule — stay
        // force-closed until the pointer actually leaves and comes back.
        group.classList.toggle("force-closed", !willOpen);
        btn.setAttribute("aria-expanded", willOpen ? "true" : "false");
      });
      // Hovering a different group must close one left open by a click —
      // CSS :hover alone has no notion of the other group's .open class.
      group.addEventListener("mouseenter", function () {
        group.classList.remove("force-closed");
        closeGroups(group);
      });
    });

    if (burger) {
      burger.addEventListener("click", function () {
        var open = nav.classList.toggle("nav-open");
        burger.setAttribute("aria-expanded", open ? "true" : "false");
        burger.setAttribute("aria-label", open ? "Close menu" : "Open menu");
        if (!open) closeGroups(null);
      });
    }

    // A click anywhere else dismisses an open dropdown; clicks inside the
    // nav are excluded so following a menu link doesn't fight this handler.
    document.addEventListener("click", function (e) {
      if (!nav.contains(e.target)) closeGroups(null);
    });

    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      closeGroups(null);
      if (nav.classList.contains("nav-open") && burger) burger.click();
    });

    // Leaving the mobile breakpoint with the panel open would strand it
    // open at a width where it's styled as a bar, not a panel.
    var wide = window.matchMedia("(min-width: 901px)");
    var onChange = function (ev) {
      if (!ev.matches) return;
      nav.classList.remove("nav-open");
      if (burger) {
        burger.setAttribute("aria-expanded", "false");
        burger.setAttribute("aria-label", "Open menu");
      }
      closeGroups(null);
    };
    if (wide.addEventListener) wide.addEventListener("change", onChange);
    else if (wide.addListener) wide.addListener(onChange);
  });
})();

/**
 * Hub-page interactivity: "The product" tab switcher + the lifecycle-arc
 * diagram's hover highlight. Promoted from variant-e 2026-09-23. Loaded on
 * every page (this is the site's one shared script), but both selectors
 * only ever match on the hub, so this is a safe no-op everywhere else.
 */
(function () {
  "use strict";

  function ready(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  ready(function () {
    // "The product" solutions switcher (pages.py product_tabs()), rebuilt
    // 2026-09-25 from a supplied design export. One stage crossfades
    // between four looping animations in same-origin iframes; each is told
    // to restart or pause over postMessage ("om-restart" / "om-pause"),
    // the protocol the export's animations listen for. A tab advances to
    // the next once its animation has run for data-dur seconds, and a
    // progress line under the active tab shows how far along it is.
    //
    // Auto-advance stops for good once the visitor picks a tab themselves
    // (they are reading that one), pauses while focus is inside the
    // section, and is off under prefers-reduced-motion. Everything pauses
    // while the section is scrolled out of view.
    document.querySelectorAll("[data-ibs]").forEach(function (root) {
      var tabs = [].slice.call(root.querySelectorAll(".ibs-tab"));
      var frames = [].slice.call(root.querySelectorAll(".ibs-frame"));
      var infos = [].slice.call(root.querySelectorAll(".ibs-info"));
      var infoWrap = root.querySelector(".ibs-infos");
      var bars = tabs.map(function (t) { return t.querySelector(".ibs-prog i"); });
      var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      var active = 0, start = performance.now(), visible = true, manual = reduce, focused = false, swapT = null;

      function post(i, type) {
        try { frames[i].contentWindow.postMessage({ type: type }, "*"); } catch (e) {}
      }
      function sync() {
        frames.forEach(function (_, j) { post(j, j === active && visible ? "om-restart" : "om-pause"); });
      }
      frames.forEach(function (f, i) {
        f.addEventListener("load", function () {
          var once = function () { post(i, i === active && visible ? "om-restart" : "om-pause"); };
          once(); setTimeout(once, 800); setTimeout(once, 2000);
          if (i === active) start = performance.now();
        });
      });

      function show(i, focus) {
        var changed = i !== active;
        active = i; start = performance.now();
        tabs.forEach(function (t, j) {
          t.setAttribute("aria-selected", j === i ? "true" : "false");
          t.tabIndex = j === i ? 0 : -1;
          bars[j].style.width = "0%";
        });
        frames.forEach(function (f, j) { f.classList.toggle("is-active", j === i); });
        sync();
        if (focus) tabs[i].focus();
        // Keep the active pill in view when the tab bar scrolls (phones),
        // without moving the page itself.
        var bar = tabs[i].parentNode, t = tabs[i];
        if (bar.scrollWidth > bar.clientWidth) {
          bar.scrollTo({ left: t.offsetLeft - (bar.clientWidth - t.offsetWidth) / 2, behavior: reduce ? "auto" : "smooth" });
        }
        if (!changed) return;
        infoWrap.classList.add("is-swapping");
        clearTimeout(swapT);
        swapT = setTimeout(function () {
          infos.forEach(function (el, j) { el.hidden = j !== i; });
          infoWrap.classList.remove("is-swapping");
        }, 200);
      }

      tabs.forEach(function (t, i) {
        t.addEventListener("click", function () { manual = true; root.classList.add("ibs-static"); show(i); });
        t.addEventListener("keydown", function (e) {
          var n = tabs.length, k = null;
          if (e.key === "ArrowRight") k = (i + 1) % n;
          else if (e.key === "ArrowLeft") k = (i - 1 + n) % n;
          else if (e.key === "Home") k = 0;
          else if (e.key === "End") k = n - 1;
          if (k === null) return;
          e.preventDefault(); manual = true; root.classList.add("ibs-static"); show(k, true);
        });
      });
      root.addEventListener("focusin", function () { focused = true; });
      root.addEventListener("focusout", function () { focused = root.contains(document.activeElement); });

      function tick(now) {
        if (!visible || manual || focused) {
          start = now - (parseFloat(bars[active].style.width) || 0) / 100 * tabs[active].dataset.dur * 1000;
        } else {
          var pct = Math.min(1, (now - start) / (tabs[active].dataset.dur * 1000));
          bars[active].style.width = (pct * 100) + "%";
          if (pct >= 1) show((active + 1) % tabs.length);
        }
        requestAnimationFrame(tick);
      }
      if (manual) root.classList.add("ibs-static");

      if ("IntersectionObserver" in window) {
        new IntersectionObserver(function (es) {
          var v = es[0].isIntersecting;
          if (v === visible) return;
          visible = v;
          // Coming back into view restarts the animation from 0:00, so the
          // progress line restarts with it.
          if (v) show(active); else sync();
        }, { threshold: 0.25 }).observe(root);
      }
      requestAnimationFrame(tick);
    });

  });
})();

/**
 * 2026-09-25 redesign interactions -- each block is a no-op on any page
 * that doesn't carry its markup.
 *   [data-fit-line]  page_head()'s <h1>: fit to one line on desktop
 *   [data-stg]       pages.py stage_stepper()
 *   [data-tms]       build_site.py testimonials() spotlight
 *   [data-case-open] case-study tiles -> <dialog>
 */
(function () {
  "use strict";

  function ready(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // One-line hero titles. CSS can't size text to its own measured width,
  // so: measure at the CSS max size with wrapping off, shrink
  // proportionally to fit, and give up (normal balanced wrapping) if that
  // would drop below MIN_PX -- a tiny one-line title is worse than a
  // well-set two-line one. Phones always wrap.
  var MIN_PX = 30;
  function fitTitles() {
    document.querySelectorAll("[data-fit-line]").forEach(function (el) {
      el.style.fontSize = "";
      el.classList.remove("is-fit");
      if (window.innerWidth < 761) return;
      el.classList.add("is-fit");
      var max = parseFloat(window.getComputedStyle(el).fontSize);
      var avail = el.clientWidth, need = el.scrollWidth;
      if (need <= avail) return;
      var size = Math.floor(max * avail / need * 0.985);
      if (size < MIN_PX) { el.classList.remove("is-fit"); return; }
      el.style.fontSize = size + "px";
    });
  }
  fitTitles();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fitTitles);
  var fitRaf = null;
  window.addEventListener("resize", function () {
    if (fitRaf) cancelAnimationFrame(fitRaf);
    fitRaf = requestAnimationFrame(fitTitles);
  });

  ready(function () {
    // ── Stage stepper ──
    document.querySelectorAll("[data-stg]").forEach(function (root) {
      var steps = Array.prototype.slice.call(root.querySelectorAll("[data-stg-step]"));
      var panels = Array.prototype.slice.call(root.querySelectorAll("[data-stg-panel]"));
      var fill = root.querySelector(".stg-line-fill");
      function show(i, focus) {
        steps.forEach(function (s, k) {
          s.classList.toggle("is-active", k === i);
          s.classList.toggle("is-done", k < i);
          s.setAttribute("aria-selected", k === i ? "true" : "false");
          s.tabIndex = k === i ? 0 : -1;  // roving tabindex, per the ARIA tabs pattern
        });
        panels.forEach(function (p, k) {
          p.classList.toggle("is-active", k === i);
          p.hidden = k !== i;
        });
        if (fill) fill.style.width = (steps.length > 1 ? i / (steps.length - 1) * 100 : 0) + "%";
        if (focus) steps[i].focus();
      }
      steps.forEach(function (s, i) {
        s.addEventListener("click", function () { show(i); });
        s.addEventListener("keydown", function (e) {
          if (e.key === "ArrowRight") { e.preventDefault(); show(Math.min(i + 1, steps.length - 1), true); }
          if (e.key === "ArrowLeft") { e.preventDefault(); show(Math.max(i - 1, 0), true); }
        });
      });
      root.querySelectorAll("[data-stg-go]").forEach(function (b) {
        b.addEventListener("click", function () {
          show(parseInt(b.getAttribute("data-stg-go"), 10));
          var top = root.getBoundingClientRect().top + window.scrollY - 90;
          if (root.getBoundingClientRect().top < 0) window.scrollTo({ top: top, behavior: reduceMotion ? "auto" : "smooth" });
        });
      });
      // Deep link to a stage by its panel id (e.g. #config-review).
      var hashIdx = panels.findIndex(function (p) { return "#" + p.id === window.location.hash; });
      show(hashIdx >= 0 ? hashIdx : 0);
    });

    // ── Testimonial spotlight ──
    document.querySelectorAll("[data-tms]").forEach(function (root) {
      var spots = Array.prototype.slice.call(root.querySelectorAll("[data-tms-spot]"));
      var picks = Array.prototype.slice.call(root.querySelectorAll("[data-tms-pick]"));
      var band = root.closest(".tm-band");
      var cur = band ? band.querySelector("[data-tms-cur]") : null;
      if (spots.length < 2) return;
      var DUR = 8000, idx = 0, timer = null, paused = false;
      root.style.setProperty("--tms-dur", DUR + "ms");
      function show(i) {
        idx = i;
        spots.forEach(function (s, k) { s.classList.toggle("is-active", k === i); s.hidden = k !== i; });
        picks.forEach(function (p, k) {
          p.classList.toggle("is-active", k === i);
          p.setAttribute("aria-pressed", k === i ? "true" : "false");
          p.setAttribute("aria-selected", k === i ? "true" : "false");
          // Restart the progress-bar animation on the newly active pick.
          var bar = p.querySelector(".tms-pick-bar");
          if (bar) { bar.style.animation = "none"; void bar.offsetWidth; bar.style.animation = ""; }
        });
        if (cur) cur.textContent = (i < 9 ? "0" : "") + (i + 1);
      }
      function schedule() {
        clearTimeout(timer);
        if (reduceMotion || paused) return;
        timer = setTimeout(function () { show((idx + 1) % spots.length); schedule(); }, DUR);
      }
      picks.forEach(function (p, i) {
        p.addEventListener("click", function () { show(i); schedule(); });
      });
      if (!reduceMotion) {
        root.classList.add("is-playing");
        // Pausing freezes the progress bar in place; resuming restarts the
        // current quote's full interval (simpler than tracking the
        // remainder, and never cuts a quote short).
        function pause() { paused = true; root.classList.add("is-paused"); clearTimeout(timer); }
        function resume() { paused = false; root.classList.remove("is-paused"); show(idx); schedule(); }
        root.addEventListener("mouseenter", pause);
        root.addEventListener("mouseleave", resume);
        root.addEventListener("focusin", pause);
        root.addEventListener("focusout", function (e) { if (!root.contains(e.relatedTarget)) resume(); });
        // Don't advance while scrolled out of view.
        if ("IntersectionObserver" in window) {
          new IntersectionObserver(function (entries) {
            entries.forEach(function (en) {
              if (en.isIntersecting) { if (!root.matches(":hover") && !root.contains(document.activeElement)) resume(); }
              else pause();
            });
          }, { threshold: 0.3 }).observe(root);
        } else schedule();
      }
    });

    // ── Challenges stages (pages.py challenges_section()) ──
    // Five stages above one panel. A stage advances every DUR ms with a
    // progress line under its name; earlier stages keep a full line. Hover,
    // keyboard focus or scrolling away pauses it; a click jumps to that
    // stage and the rotation carries on from there. Off entirely under
    // prefers-reduced-motion (the chosen stage's line just shows full).
    document.querySelectorAll("[data-ibl]").forEach(function (root) {
      var tabs = [].slice.call(root.querySelectorAll(".ibl-tab"));
      var nodes = [].slice.call(root.querySelectorAll(".ibl-node"));
      var panels = [].slice.call(root.querySelectorAll(".ibl-panel"));
      var bars = tabs.map(function (t) { return t.querySelector(".track i"); });
      if (tabs.length < 2) return;
      var DUR = 5000, active = 0, start = performance.now(), last = start, hold = false, visible = true;
      if (reduceMotion) root.classList.add("ibl-static");
      function show(i, focus) {
        active = i; start = performance.now();
        tabs.forEach(function (t, j) {
          t.setAttribute("aria-selected", j === i ? "true" : "false");
          t.tabIndex = j === i ? 0 : -1;
          bars[j].style.width = reduceMotion ? "" : (j < i ? "100%" : "0%");
        });
        nodes.forEach(function (n, j) { n.classList.toggle("is-on", j === i); });
        panels.forEach(function (p, j) { p.hidden = j !== i; p.classList.toggle("is-on", j === i); });
        if (focus) tabs[i].focus();
      }
      root.querySelectorAll("[data-ibl-go]").forEach(function (el) {
        el.addEventListener("click", function () { show(+el.getAttribute("data-ibl-go")); });
      });
      tabs.forEach(function (t, i) {
        t.addEventListener("keydown", function (e) {
          var n = tabs.length, k = null;
          if (e.key === "ArrowRight") k = (i + 1) % n;
          else if (e.key === "ArrowLeft") k = (i - 1 + n) % n;
          else if (e.key === "Home") k = 0;
          else if (e.key === "End") k = n - 1;
          if (k === null) return;
          e.preventDefault(); show(k, true);
        });
      });
      var body = root.querySelector(".ibl-body");
      body.addEventListener("mouseenter", function () { hold = true; });
      body.addEventListener("mouseleave", function () { hold = false; });
      root.addEventListener("focusin", function () { hold = true; });
      root.addEventListener("focusout", function (e) { if (!root.contains(e.relatedTarget)) hold = false; });
      if ("IntersectionObserver" in window) {
        new IntersectionObserver(function (es) { visible = es[0].isIntersecting; }, { threshold: 0.25 }).observe(root);
      }
      show(0);
      if (reduceMotion) return;
      function tick(now) {
        var dt = now - last; last = now;
        if (hold || !visible) start += dt;
        var p = Math.min(1, (now - start) / DUR);
        bars[active].style.width = (p * 100) + "%";
        if (p >= 1) show((active + 1) % tabs.length);
        requestAnimationFrame(tick);
      }
      requestAnimationFrame(tick);
    });

    // ── Case-study dialogs ──
    function openCase(id) {
      var d = document.getElementById(id);
      if (!d || typeof d.showModal !== "function") return false;
      if (!d.open) d.showModal();
      document.documentElement.classList.add("has-dialog");
      return true;
    }
    document.querySelectorAll("dialog.case-dialog").forEach(function (d) {
      d.addEventListener("close", function () {
        document.documentElement.classList.remove("has-dialog");
        if (window.location.hash === "#" + d.id) history.replaceState(null, "", window.location.pathname + window.location.search);
      });
      // Click on the backdrop (the dialog element itself, outside its content box) closes.
      d.addEventListener("click", function (e) {
        if (e.target !== d) return;
        var r = d.getBoundingClientRect();
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) d.close();
      });
      var btn = d.querySelector("[data-case-close]");
      if (btn) btn.addEventListener("click", function () { d.close(); });
    });
    document.querySelectorAll("[data-case-open]").forEach(function (a) {
      a.addEventListener("click", function (e) {
        var id = a.getAttribute("data-case-open");
        if (openCase(id)) {
          e.preventDefault();
          history.replaceState(null, "", "#" + id);
        }
      });
    });
    if (/^#case-\d+$/.test(window.location.hash)) openCase(window.location.hash.slice(1));
  });
})();

