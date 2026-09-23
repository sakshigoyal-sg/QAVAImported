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
        btn.setAttribute("aria-expanded", willOpen ? "true" : "false");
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
