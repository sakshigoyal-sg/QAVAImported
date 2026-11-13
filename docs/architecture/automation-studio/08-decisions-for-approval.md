# 08 — Decisions Requiring Your Approval

Only genuine product or architecture choices are listed. Everything else in the blueprint is an engineering decision and will proceed once you approve.

| # | Decision | Recommendation | Alternatives | Why it matters |
|---|---|---|---|---|
| **D1** | Fate of `fusion_test_studio/` | **Port its proven modules into the portal Studio; freeze the standalone app and mark it deprecated at MVP** | (a) Keep both products; (b) Import it directly into the portal (breaks its designed isolation); (c) Delete it now | Two recorders and two databases contradict "one integrated product" |
| **D2** | First execution target | **Local worker process on the QAVA host (MVP); cloud worker + customer agent together in R2** | Customer agent in MVP (+3 ew, delays R1) | Regulated customers may refuse to give a vendor cloud their Fusion credentials. If your first pilot customer is one of them, the agent moves into MVP |
| **D3** | In-extension replay (panel disagreement D1) | **"Check steps" only (highlight, no clicks); "Run now" always uses a Playwright worker** | Keep Stepwise synthetic replay behind a "Quick replay (unverified)" toggle | A second, less faithful playback engine can contradict the real verdict |
| **D4** | Reusable components in MVP | **One built-in system component ("Sign in & open task"); user-defined components in R2** | Full components in MVP (+3 ew) | Reuse is a top competitive feature, but it is a large slice |
| **D5** | Stepwise source control | **Move Stepwise into the QAVA repo as `extension/qava-recorder/`** (it currently has no git history) | Separate repository for the extension | One versioned contract between extension and portal; CI covers both |
| **D6** | Who may author and run tests | **Owner or explicit project member holding the RBAC permission** (`RECORD_AUTOMATION` / `APPROVE_AUTOMATION` / `EXECUTE_AUTOMATION`) | Keep today's owner-only rule for all mutations | Today an explicit member can see a project but cannot author or run anything in it. Owner-only makes team testing impossible. The change is limited to Studio routes |
| **D7** | Fusion pod for the reliability gate | **A dedicated DEV/TEST pod, plus 2 non-MFA test identities, from Stage 3** | Customer pod per pilot | Without it no Fusion compatibility claim can be made (gate G2) |
| **D8** | Extension distribution | **Unlisted Chrome Web Store + Edge Add-ons listings, plus an enterprise-policy install guide** | Policy-only (self-hosted CRX); public listing | Affects how fast pilot customers can install, and the store review timeline |
| **D9** | Replace existing nav entries | **Retire "Automation Operations" and "Flow Builder" nav items when the Studio ships (redirect into it)** | Keep them alongside | Coexisting UIs dilute the product experience |
| **D10** | Feature branch | **`feature/automation-studio` off `develop`** | Any name you prefer | Required by the brief before Stage 1 |

Once these are answered, Stage 1 ([06-roadmap.md](06-roadmap.md)) can begin. No commits or merges will be made without your explicit approval.
