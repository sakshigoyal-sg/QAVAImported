# Fusion Test Studio architecture boundary

## Product hierarchy

`TestPlan -> TestSuite -> TestCase -> AutomationFlow -> ExecutionRun -> PublishedReport`

Recording is one producer of an `AutomationFlow`; it is not the product root.
Test cases can also originate from manual authoring, requirements, FDDs, release
impact, governed libraries, or imports.

## Isolation rule

TM-0 runs in this standalone package. It imports no Oracle AI Portal modules,
uses no portal routes, and writes no portal data. Future integration is through
a versioned, hashed, signed package whose disposition is always `DRAFT_ONLY`.

## Component boundary

```text
Recorder -> immutable events -> Normalizer -> semantic flow
                                              |      |
                                     Review Studio  Playback
                                              |      |
                                      signed package evidence
                                              |      |
                                  future governed portal import
```

## Decisions

1. A Playwright-managed browser is the initial capture runtime. The capture
   protocol is runtime-neutral so a browser extension can be added later.
2. Semantic actions are authoritative; raw clicks and generated code are not.
3. Multiple locator candidates are retained and ranked. Dynamic IDs, absolute
   XPath, positional CSS, and coordinates are not trusted identities.
4. Secret values are represented only by references. Captured browser storage,
   cookies, authorization headers, and passwords are never package content.
5. Sensitive business actions require explicit execution approval.
6. Self-healing creates a proposal or a new locator version; it never silently
   overwrites the governed locator history.
7. Published reports are immutable manifests over exact plan, suite, case,
   flow, run, environment, and evidence versions.
8. Playwright is an internal implementation dependency. Product distribution
   bundles Chromium and the runtime in a signed execution agent; end users are
   never expected to install developer tooling.

## Deferred after TM-0

- durable standalone persistence and migrations;
- Playwright browser process and injected capture script;
- Test Manager and Review Studio interfaces;
- suite/plan scheduler and parallel execution workers;
- governed self-healing implementation;
- portal import adapter and Knowledge Graph lineage.
