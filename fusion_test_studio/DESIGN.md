# Fusion Test Studio architecture boundary

## Product hierarchy

`TestPlan -> TestSuite -> TestCase -> AutomationFlow -> ExecutionRun -> PublishedReport`

Recording is one producer of an `AutomationFlow`; it is not the product root.
Test cases can also originate from manual authoring, requirements, FDDs, release
impact, governed libraries, or imports.

## Isolation and integration rule

The implementation remains contained in `fusion_test_studio/` so it can be reviewed
and integrated without colliding with concurrent Oracle AI Portal work. Within the
Studio, extension recordings are project-bound and become DRAFT test cases. A later
Oracle AI Portal integration must preserve the same review, environment, activation,
execution, evidence, and tenant gates.

## Component boundary

```text
Browser extension -> one-time pairing -> durable immutable events
Managed fallback ---------------------> Normalizer -> semantic flow
                                              |      |
                                     Review Studio  Playback
                                              |      |
                                      signed package evidence
                                              |      |
                                  future governed portal import
```

## Decisions

1. A Manifest V3 browser extension is the primary capture runtime. Playwright is
   the managed playback runtime and local recording fallback.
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

## Remaining integration boundary

The standalone Studio has durable test cases, suites, plans, runs, immutable reports,
managed playback, locator candidates, healing proposals, and extension ingestion.
Embedding these screens and records into the main Oracle AI Portal remains a separate
merge packet because that portal is undergoing concurrent development. Authentication,
organization/project authorization, signed extension distribution, enterprise device
policy, scheduling, and Knowledge Graph lineage must use the portal's existing governed
services during that integration; the standalone pairing endpoint is local-development
only and is not a production authentication boundary.
