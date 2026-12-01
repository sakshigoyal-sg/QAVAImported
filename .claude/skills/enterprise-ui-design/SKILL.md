---
name: enterprise-ui-design
description: Use when designing or reviewing enterprise UI in the portal: data tables, filters, dashboards, empty and error states, status indicators, keyboard and ARIA behaviour, WCAG 2.2 AA checks, task-oriented navigation. Reference practice from Carbon, WAI-ARIA APG, WCAG, Fluent; do not adopt their component libraries.
---

Sources read 2026-12-01. Oracle Redwood, SAP Fiori and enterprise IA literature were **UNREAD** (Redwood page empty, Fiori HTTP 403): do not claim Redwood or Fiori conformance from this skill. Navigation structure for QAVA: `workspace-navigation`.

## Tables and filters (IBM Carbon)
- Use a table to find specific records or list all of a user's resources, not as a spreadsheet. Toolbar holds only global actions (max five). Selection shows a batch-action bar and disables per-row actions; offer Cancel. Sort has three states, icon only on the sorted column; pagination at the bottom with items-per-page. https://carbondesignsystem.com/components/data-table/usage/
- Filters: "Apply" for multi-category or slow data, instant for single-category; show the applied-filter count when collapsed and allow clearing without reopening. https://carbondesignsystem.com/patterns/filtering/

## Dashboards
Rank by importance, few metrics, one colour per dataset; exploration views keep consistent chart layout and link filters across charts. https://carbondesignsystem.com/ (pattern page UNREAD, 404).

## Empty, error and status
- Empty states: no data / user action / error; positive title, one clear next action, no dead ends; errors in plain language without codes, with ranked fixes; decorative art `alt=""`.
- Status: never colour alone (colour plus symbol or label), 3:1 contrast, highest severity wins when consolidated, skip indicators when no action follows. https://carbondesignsystem.com/patterns/status-indicator-pattern/

## Accessibility
- WAI-ARIA (UNVERIFIED against the cited landing page, which does not state these; verify on the APG "Read Me First" and the grid/data-grid pattern pages before relying on them): no ARIA is better than bad ARIA; a role promises its keyboard behaviour. Grid pattern only for interactive cells (one tab stop, arrows/Home/End, Enter/F2 edit, Esc back, `aria-sort`, `aria-rowcount` for virtualised); plain table for static data. https://www.w3.org/WAI/ARIA/apg/
- WCAG 2.2 (the cited index page confirms only the criterion numbers and names; sizes and levels must be read on each criterion's own Understanding page, and `scroll-padding` is an implementation tip, not WCAG text): target size 24x24 CSS px (2.5.8); focused control not hidden by sticky headers, use `scroll-padding` (2.4.11); authentication allows paste and password managers (3.3.8). https://www.w3.org/WAI/WCAG22/Understanding/
- Fluent principles: built for focus (less clutter), inclusive early. https://fluent2.microsoft.design/design-principles

## QAVA checks
Names agree across sidebar, title, tab and breadcrumb; no native dialogs (`ui-kit.js`); keyboard path for every action; large lists have filter and sort. Use the `ux-reviewer` agent for a bounded review.
