# Evidence file: GDPR and Privacy — legal/regulatory reference material

**Purpose:** Raw research material for Section 8 (GDPR and Privacy) of
`docs/enterprise-assurance/QAVA-Enterprise-Security-Privacy-Data-Governance-and-Fusion-Connectivity.md`.
This is NOT a legal opinion and NOT a compliance conclusion. Every analysis below
requires confirmation from qualified legal counsel before being relied upon or
quoted to a customer. Sources were checked via web search on **2026-11-05**
(the session's "today" date) — note that several results surfaced 2026-dated
secondary commentary that could not be cross-checked against the EDPB/Commission's
own pages directly in this pass; those are flagged inline as "unverified primary
source" and must be re-checked against EUR-Lex / edpb.europa.eu / ico.org.uk
before being cited externally.

Context assumed for this research (given by the requester): QAVA is an Oracle
Fusion Cloud AI testing/assurance SaaS platform built by InfoBeans (India-based),
used by enterprise customers globally including the EU, processing Oracle Fusion
configuration data, uploaded business documents (FDDs/BRDs), test cases, and
potentially employee/supplier data indirectly via Oracle Fusion HCM/SCM modules.
It uses external LLM providers (Anthropic, Groq, OpenRouter, Together, Cerebras,
Gemini, OpenAI, OCI).

---

## 1. GDPR territorial applicability (Article 3)

**Primary authority to cite in the final document:** GDPR Article 3 itself
(EUR-Lex), and EDPB **Guidelines 3/2018 on the territorial scope of the GDPR**
(Article 3), finalised 12 November 2019 after public consultation.

The Article 3 test has two independent limbs:

- **Article 3(1) — establishment test.** GDPR applies to processing carried out
  "in the context of the activities of an establishment" of a controller or
  processor in the EU, regardless of whether the processing itself takes place
  in the EU. This would catch InfoBeans only if InfoBeans (or a QAVA-related
  entity) has an EU establishment whose activities the processing is "inextricably
  linked" to — a fact question, not something resolvable from source code.
- **Article 3(2) — targeting test.** Independently of any EU establishment, GDPR
  applies to a non-EU controller/processor when the processing relates to (a)
  offering goods or services to data subjects in the EU (paid or free), or (b)
  monitoring the behaviour of data subjects in the EU, as far as that behaviour
  takes place within the EU.

**What the EDPB Guidelines say about processors specifically** (per the
Guidelines, as summarized by secondary commentary — the PDF itself is the
authority): processing activities are assessed **per activity**, not per entity
— some of a processor's activities may fall inside GDPR's scope while others
fall outside it. For a non-EU processor: if a non-EU controller is itself caught
by Article 3(2)'s targeting rules, and the non-EU processor's activities are
connected to that targeting, the **processor also falls within Article 3(2)**
and must comply with the processor-specific obligations of the GDPR (Article 28,
confidentiality, security, breach assistance, etc.) — not the full controller
obligation set.

**Practical read for QAVA (preliminary, not a legal conclusion):** If any QAVA
customer is itself an EU-established company, or is offering goods/services to
EU data subjects via Oracle Fusion (e.g., an EU-based company running its HCM/SCM
through Fusion with InfoBeans's assistance), and that customer's own processing
of its EU employees'/suppliers' data is GDPR-covered, then InfoBeans's processing
on that customer's behalf (as a sub-processor/processor providing the QAVA
platform) is very likely also brought within Article 3(2) scope — **regardless
of InfoBeans having no EU office**. This must be confirmed per customer, not
assumed platform-wide.

**Source:** EDPB Guidelines 3/2018 (finalized 14 Nov 2019; en.pdf mirrored at
`datenrecht.ch`), summarized via secondary commentary (AL Goodbody, Fieldfisher,
InsidePrivacy) — checked 2026-11-05. **Recommend fetching the EDPB's own current
PDF from edpb.europa.eu directly before citing in a customer-facing document.**

---

## 2. Controller vs Processor roles (Articles 4, 24, 28) and DPA minimum content

**Role determination.** GDPR Article 4(7)-(8) defines "controller" as the entity
that determines the purposes and means of processing, and "processor" as the
entity processing on the controller's behalf. For a typical QAVA engagement, the
**customer is very likely the Controller** (it owns the Oracle Fusion
relationship, decides what data QAVA processes, and determines the purpose —
testing/assurance of its own environment) and **InfoBeans is very likely the
Processor**. This is the default expectation for a SaaS vendor and should be
confirmed in each Master Services Agreement, not inferred from this platform
analysis alone. **Joint controllership** could arise if InfoBeans independently
decides on purposes beyond the customer's instructions (e.g., using customer
data to build globally-shared knowledge-base content without the customer's
instruction/consent — see Section 5 of the main document on knowledge sharing,
and `core/knowledge_base.py`'s provenance/scope model) — this is a real risk
point to flag, not a settled fact.

**Article 28(3) — mandatory DPA content.** Per Article 28(3) and ICO guidance
(dataprotection.ie / ico.org.uk, summarized via secondary sources — verify
against EUR-Lex Article 28 directly), a processor contract must specify, at
minimum:
- The **subject-matter, duration, nature and purpose** of processing, the types
  of personal data and categories of data subjects (a generic "providing
  services" description fails this requirement).
- The processor must process **only on the controller's documented
  instructions** — including instructions about third-country/international
  transfers (Art. 28(3)(a)).
- Confidentiality of authorized personnel (Art. 28(3)(b)).
- Appropriate security measures per Article 32 (Art. 28(3)(c)).
- **Sub-processor rules**: the processor must not engage a sub-processor
  without the controller's prior specific or general written authorization,
  and must flow down the same Article 28(3) obligations to any sub-processor
  it does engage (Art. 28(3)(d)) — **this is directly relevant to QAVA's use
  of multiple LLM providers (Anthropic, Groq, OpenRouter, Together, Cerebras,
  Gemini, OpenAI, OCI) as sub-processors**; each must be named/categorized and
  authorized in the customer DPA, and each needs its own flow-down obligations.
- Assistance to the controller in responding to data subject rights requests
  (Art. 28(3)(e)).
- Assistance with breach notification and DPIAs (Art. 28(3)(f)).
- At contract end, delete or return all personal data at the controller's
  choice (Art. 28(3)(g)).
- Make available information necessary to demonstrate compliance, and allow
  for/contribute to audits (Art. 28(3)(h)).
- Must be **in writing, including electronic form** (Art. 28(9)).

**Source:** EUR-Lex Article 28 text (not independently re-fetched this pass;
summarized via ICO / dataprotection.ie / Kingsley Napley commentary) — checked
2026-11-05. **Recommend pulling the exact EUR-Lex Article 28 text verbatim
before this becomes a customer-facing commitment document**, since several
sources here are vendor blogs, not primary law.

---

## 3. International data transfers

### 3a. EU–US Data Privacy Framework (DPF) — current status

- The DPF (Commission adequacy decision **2023/1795**, adopted 10 July 2023)
  **is still formally in force** as of the check date (2026-11-05): no court
  has annulled it.
- **Legal challenge history:** Philippe Latombe's annulment action (Case
  T-553/23) was **dismissed by the EU General Court on 3 September 2025**,
  upholding the adequacy decision. Secondary sources indicate Latombe could
  appeal to the CJEU; **no source found in this search confirms whether an
  appeal was actually filed** — this must be checked against curia.europa.eu
  before relying on "no pending appeal."
- **New pressure, mid-2026 (flagged as recent/less-verified):** Secondary
  sources (ppc.land and a law-firm-adjacent blog, not EDPB/Commission primary
  pages) report that a US Supreme Court ruling on **29 June 2026** concerning
  FTC commissioner independence prompted **noyb** to write to the European
  Commission on 30 June 2026 calling for an "orderly withdrawal" from the DPF
  adequacy decision, and the **EDPB Chair wrote to Commissioner Michael
  McGrath on 31 July 2026** asking for an assessment of the ruling's effect on
  the FTC's ability to enforce DPF commitments (the FTC is the enforcement body
  for DPF-certified US companies). **This is a live, evolving situation as of
  the document's drafting date and must be re-verified against
  edpb.europa.eu / ec.europa.eu immediately before the final document ships**,
  not relied upon from this one search pass.
- **Practical implication for QAVA:** Of the LLM providers used (Anthropic,
  OpenAI, Groq, OpenRouter, Together, Cerebras, Gemini/Google, OCI/Oracle),
  whichever operate in the US and rely on DPF self-certification as their
  transfer mechanism for EU customer data **carry transfer-mechanism risk that
  is actively in flux**, not a stable, closed question. A contingency (SCCs as
  a fallback mechanism, not just DPF reliance) should be recommended in the
  roadmap.

**Source:** Commission adequacy decision 2023/1795 (not re-fetched this pass);
General Court Case T-553/23 judgment, 3 Sept 2025 (via Mondaq/JDSupra secondary
summaries); ppc.land, gblock.app (2026 FTC/noyb items, **unverified primary
source — re-check before citing**) — checked 2026-11-05.

### 3b. Transfers to India (InfoBeans's own team location)

- **Confirmed: India has NO EU Commission adequacy decision.** The
  Commission's current adequacy list runs to roughly 15 jurisdictions (UK,
  Switzerland, Japan, South Korea, New Zealand, Israel, Uruguay, Argentina,
  several Crown Dependencies, Andorra, Faroe Islands, Guernsey, Isle of Man,
  Jersey, and the DPF for the US) — **India, China, Brazil, and Australia are
  explicitly absent.**
- India raised the idea of seeking adequacy in 2019 (pending its own data
  protection law); its **Digital Personal Data Protection Act, 2023** is now in
  force, but **no source in this search found evidence of a Commission
  adequacy assessment of India being underway or completed.**
- **Consequence for QAVA:** Any EU customer personal data that reaches
  InfoBeans personnel or infrastructure in India (support staff, engineering,
  or data genuinely stored/processed there) requires an **Article 46
  safeguard** — in practice, the 2021 Standard Contractual Clauses (Controller-
  to-Processor or Processor-to-Processor module as appropriate) **plus a
  documented Transfer Impact Assessment (TIA)** (see §3c below) — it cannot
  rely on adequacy. This is a structural, not incidental, compliance
  requirement given InfoBeans's India base, and should be an explicit, named
  item in the document's open-decisions appendix, not glossed over.
- Review cycle: Article 97 GDPR requires the Commission to periodically review
  adequacy decisions (currently a 4-year cycle); the first review report
  (January 2024) maintained all 11 jurisdictions then covered — this is
  housekeeping context, not directly actionable for India.

**Source:** Commission's "adequacy decisions" page structure as described by
Hunton Andrews Kurth (19 Jan 2024 review article) and Legiscope/DPDPA.com
commentary (not primary Commission page re-fetched this pass — **recommend
pulling the live list from ec.europa.eu/info/law/law-topic/data-protection/
international-dimension-data-protection/adequacy-decisions_en before quoting a
jurisdiction count externally**) — checked 2026-11-05.

### 3c. 2021 Standard Contractual Clauses (SCCs) and the Transfer Impact Assessment (TIA) requirement

- The European Commission adopted new, modular SCCs in **June 2021**
  (Implementing Decision (EU) 2021/914), replacing the pre-GDPR 2001/2010 SCC
  sets. New contracts had to use the new clauses from **27 September 2021**;
  the old clauses remained usable for existing relationships until a cutoff
  (sources differ: one gives 15 months from Sept 2021, i.e., ~Dec 2022; the
  transition period for pre-existing contracts to fully migrate is commonly
  cited as having closed **27 December 2022** — confirm exact date against the
  Commission decision text).
- **The core Schrems II-driven addition is Clause 14 — the Transfer Impact
  Assessment.** Following the CJEU's *Schrems II* ruling (invalidating
  Privacy Shield and requiring a case-by-case assessment of third-country law
  even under SCCs), **Clause 14 of the 2021 SCCs requires the data exporter and
  importer to jointly assess, before transfer, whether the laws/practices of
  the destination country (including government surveillance/access powers)
  allow the importer to meet its SCC obligations in practice** — not just sign
  the clauses. Clause 15 separately obliges the importer to notify/challenge
  government data-access requests where lawfully possible.
- **The assessment must be documented** and made available to supervisory
  authorities on request — it is not a one-time tick-box; practitioner
  commentary is consistent that "signing the SCCs" alone, without a recorded
  TIA, does not satisfy the requirement.
- **Applicability to QAVA:** Any SCC used for (a) EU-customer-data → InfoBeans
  India, or (b) EU-customer-data → a US-based LLM provider not relying on
  (or supplementing) DPF, needs its own documented TIA — these are not
  interchangeable; a TIA done for "transfers to the US" does not cover
  "transfers to India" and vice versa.

**Source:** Commission Implementing Decision (EU) 2021/914 (not independently
re-fetched this pass — recommend pulling the clauses' exact Clause 14/15 text
from the Commission's SCC page before quoting); summarized via Nixon Peabody,
Taylor Wessing, Morgan Lewis 2021 client alerts — checked 2026-11-05.

### 3d. UK GDPR / ICO — divergence from EU regime

- The UK, post-Brexit, runs a parallel "UK GDPR" regime enforced by the ICO,
  with its **own adequacy list** (distinct from, but overlapping, the EU's) and
  its **own transfer mechanism**: the **International Data Transfer Agreement
  (IDTA)**, or the **UK Addendum to the EU's 2021 SCCs**, both in force since
  **21 March 2022**. Organisations may use either the IDTA directly or attach
  the UK Addendum to the EU SCCs they already have in place for the same
  transfer — avoiding the need to run two separate contract sets.
- Where the destination country has **UK adequacy**, no Article 46 mechanism
  or Transfer Risk Assessment (TRA, the UK's equivalent of the EU's TIA) is
  required.
- For a **non-DPF-certified US recipient**, a UK export still needs an
  IDTA/Addendum **plus a TRA** — mirroring the EU's TIA requirement
  structurally, though under separate UK guidance (the ICO's TRA tool differs
  somewhat from the EDPB's recommended methodology — treat as a related but
  distinct assessment, not a drop-in substitute for the EU TIA).
- No evidence found of a 2026 change to this framework; the two 2026-dated
  sources that appeared in search results were vendor-blog content that could
  not be verified against ico.org.uk directly in this pass.

**Source:** ICO IDTA/Addendum effective-date commentary (Clarks Legal, Geldards,
SCL) — checked 2026-11-05. **Recommend confirming current IDTA/TRA guidance
directly on ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/
international-transfers/ before citing.**

---

## 4. Data subject rights (Articles 15–21) — baseline technical expectations

Articles 15–21 give data subjects: **access** (Art. 15), **rectification**
(Art. 16), **erasure/"right to be forgotten"** (Art. 17), **restriction of
processing** (Art. 18), **portability** (Art. 20), and **objection** (Art. 21).
As **Processor**, InfoBeans's GDPR duty is not to respond to these requests
directly (that is the Controller/customer's job) but, per Article 28(3)(e), to
**assist the controller, "taking into account the nature of the processing," by
appropriate technical and organisational measures** to fulfil these requests.

**For a document like this, the practical, technically-checkable baseline
questions are** (answers belong in the main document's Section 8, sourced from
the code-evidence files, not this legal-research file):
- Can a specific customer's/user's personal data be **located** across every
  store it might land in (SQLite tables, ChromaDB embeddings, Redis/agent
  memory, uploaded files, generated outputs, audit logs, backups)? (Access,
  Rectification, Erasure, Portability all depend on this first.)
- Is there an **actual delete path**, or does `expires_at`/retention metadata
  exist only as an unenforced field? (See the AI/data evidence file for the
  `knowledge_base` `expires_at` finding.)
- Can erasure be done **without destroying another customer's/user's
  legitimately co-mingled data** (shared knowledge base entries, aggregate
  audit logs)?
- Is there an export format for portability (Art. 20 requires "structured,
  commonly used, machine-readable format")?
- Objection/restriction (Arts. 18, 21) require a way to **flag a record as
  "restricted" without deleting it** (e.g., pause an active job, stop using a
  specific record in AI prompts) — a materially different capability than
  delete.

None of these are legal questions — they are code/architecture questions. Flag
in the main document as **"technical capability: [status per code evidence]; legal
sufficiency: requires confirmation from counsel that the capability, as built,
discharges the Art. 28(3)(e) assistance duty for this specific controller's
SLAs."**

**Source:** GDPR Articles 15–21, 28(3)(e) (EUR-Lex, not independently re-fetched
— text is stable/well-known and low ambiguity-risk for this summary level) —
checked 2026-11-05.

---

## 5. DPIA requirements (Article 35)

**Three mandatory categories (Article 35(3)):** a DPIA is *always* required for
(a) systematic and extensive automated evaluation of personal aspects,
including profiling, with legal or similarly significant effects on the
individual; (b) large-scale processing of special categories of data
(Art. 9) or criminal-conviction data; (c) systematic monitoring of a publicly
accessible area on a large scale.

**The nine EDPB criteria (WP248 rev.01, adopted by Article 29 Working Party,
endorsed by EDPB):** used to assess borderline cases not automatically caught
by Art. 35(3). The nine are commonly listed as: (1) evaluation or scoring,
(2) automated decision-making with legal or similarly significant effect,
(3) systematic monitoring, (4) sensitive data or data of a highly personal
nature, (5) data processed on a large scale, (6) matching or combining
datasets, (7) data concerning vulnerable data subjects, (8) innovative use or
application of new technological or organisational solutions, (9) processing
that in itself prevents data subjects from exercising a right or using a
service/contract.

**Trigger rule:** the commonly-cited rule of thumb is that **meeting 2 or more
of the 9 criteria** generally warrants a DPIA (some single-criterion cases may
still warrant one; this is a presumption for the controller to weigh, not an
automatic statute, and the final call under Art. 35(2) rests with the
controller, ideally with DPO input). Criteria are assessed **before** any
planned mitigations/safeguards are factored in.

**National supervisory-authority lists (Art. 35(4)):** each EU member state's
DPA publishes its own supplementary list of processing types requiring a DPIA
— these can be stricter than the EU-wide criteria and are **customer/
jurisdiction-specific**, not something QAVA can pre-answer generically.

**Relevance to QAVA (preliminary):** Using AI (criterion 8 — innovative/new
technology) to process a customer's employee or supplier data pulled from
Oracle Fusion HCM/SCM (criterion 4/5, depending on scale and whether any
special-category data like health/disability accommodation data appears in
HCM records) at the scale implied by "testing an enterprise Fusion
environment" plausibly **meets 2+ of the 9 criteria in at least some customer
engagements** — meaning a DPIA may be warranted for that specific customer's
specific use of QAVA, done by the Controller (the customer), with QAVA/
InfoBeans providing the technical facts needed to complete it (not performing
the DPIA itself — DPIAs are a controller obligation). This is a per-customer,
per-use-case judgment, not a platform-wide default, and the document should
say so rather than claim QAVA either requires or never requires a DPIA.

**Source:** GDPR Art. 35, WP248 rev.01 (Article 29 Working Party, endorsed by
EDPB) — summarized via secondary legal commentary (bdemerson.com, Golden Data
Medium series, SCL) — checked 2026-11-05. **Recommend pulling WP248 rev.01
directly from edpb.europa.eu before quoting the 9 criteria verbatim in a
customer-facing document** — the wording here is a paraphrase of secondary
sources, not a verified direct quote.

---

## 6. Article 27 — EU representative for non-EU processors

- **Trigger:** A non-EU controller or processor that is subject to GDPR under
  **Article 3(2)** (the targeting test — offering goods/services to, or
  monitoring, EU data subjects) must designate a **written-mandate EU-based
  representative** under Article 27, who acts as a point of contact for
  supervisory authorities and data subjects.
- **Processor-specific nuance:** A non-EU processor acting *purely* on a
  controller's documented instructions, where the processor itself has no
  independent targeting relationship with EU data subjects, may fall outside
  Article 3(2) and thus not need its own Article 27 representative — but
  **where the processor is independently caught by 3(2)** (e.g., it directly
  interacts with or monitors EU data subjects in its own right, not just via
  the controller's instruction), Article 27 does apply to it as well. This is
  a fact-specific determination that should be made per the actual contractual
  and technical relationship InfoBeans has with each EU customer's data
  subjects (e.g., if InfoBeans operations staff in India directly query/touch
  records about named EU employees, that leans toward "caught").
- **Exemptions (Art. 27(2)):** a narrow carve-out exists for processing that is
  "occasional," does not include large-scale special-category/criminal data,
  and is unlikely to result in a risk to data-subject rights — this exemption
  should **not be assumed to apply** to a continuously-operating enterprise
  SaaS platform without specific analysis.
- **No liability shift:** appointing a representative does **not** change or
  reduce InfoBeans's own liability or exposure to enforcement (Art. 27(5)) —
  it is a procedural/contact-point obligation, not a liability-transfer
  mechanism.
- **Enforcement:** failure to designate a required representative can itself
  be separately sanctioned by a supervisory authority.

**Source:** GDPR Art. 27 (EUR-Lex, stable/well-known text); secondary
commentary (GDPRLocal, TechGDPR, Scheja & Partners) — one vendor page found to
contain an **incorrect** statement of the rule (claimed Art. 27 requires
non-EU businesses to establish *in* the EU — this is backwards; flagged and
excluded) — checked 2026-11-05.

---

## 7. Breach notification (Articles 33–34)

- **Controller's duty (Art. 33(1)):** notify the competent supervisory
  authority "without undue delay and, where feasible, not later than 72 hours
  after having become aware" of a personal-data breach, unless the breach is
  unlikely to result in a risk to individuals. A notification after 72 hours
  must be accompanied by reasons for the delay (Art. 33(1), last sentence).
- **Processor's duty (Art. 33(2)):** a processor (InfoBeans's role, see §2)
  must notify the **controller** (the customer) "without undue delay" upon
  becoming aware of a breach — **GDPR sets no fixed numeric deadline for this
  processor→controller step**, though EDPB Guidelines 9/2022 reportedly
  recommend processors aim to notify within their own 72-hour-equivalent
  window so the controller still has runway to meet its own 72-hour clock to
  the regulator. **This EDPB Guidelines 9/2022 detail should be verified
  directly** — it was not independently re-fetched in this pass, only
  referenced by a secondary source.
- **When does the controller's 72-hour clock start** relative to the
  processor's notice? Sources in this search **disagreed**: one framing says
  the controller's clock starts when the *processor* informs it (not when the
  processor first detected the incident); this is a materially important,
  contested detail that **must be verified against EDPB Guidelines 9/2022
  directly**, not asserted in the final document from this research alone.
- **Data-subject notification (Art. 34):** required only where the breach is
  likely to result in a **high risk** to the rights and freedoms of natural
  persons — a higher bar than the regulator-notification trigger, and again a
  **controller** obligation that InfoBeans as processor would only assist with.
- **Practical/contractual layer:** many real-world DPAs impose a **tighter,
  contractual** processor-to-controller notification window (commonly 24–48
  hours) that is *stricter than* the GDPR's bare "without undue delay" —
  this is a negotiated DPA term, not a statutory requirement, and should be
  decided and stated explicitly in InfoBeans's own DPA template rather than
  left to the statutory floor.

**Source:** GDPR Arts. 33–34 (EUR-Lex, stable text); EDPB Guidelines 9/2022 on
breach notification (referenced only via secondary summary — **not
independently fetched this pass, recommend doing so before finalizing this
section**) — checked 2026-11-05.

---

## 8. EU AI Act — preliminary relevance (flagged as requiring legal confirmation)

- Regulation (EU) 2024/1689 (the "EU AI Act") sets out **Annex III** as the
  list of "high-risk" AI system use-case categories (eight areas total).
  **Point 4 of Annex III covers "employment, workers' management and access to
  self-employment"** — explicitly including AI systems used to: recruit or
  select persons (e.g., targeted job ads, screening/filtering applications,
  evaluating candidates); and make decisions affecting terms of a
  work-related relationship, promotion/termination, task allocation based on
  individual behaviour/traits, or **monitor and evaluate the performance and
  behaviour of persons in work-related relationships.**
- **Preliminary read for QAVA (NOT a legal conclusion — flag explicitly as
  requiring counsel review):** QAVA's core function is Oracle Fusion
  **test-case generation, configuration review, and test execution/assurance**
  — it is not, on the facts available from the codebase, a system that makes
  or materially informs decisions about hiring, promotion, termination, task
  allocation, or performance evaluation of natural persons. On a plain reading,
  this looks like it sits **outside** Annex III point 4's employment category.
  However: (a) if QAVA's AI ever analyzes or summarizes HCM configuration or
  data in a way a customer could repurpose into an employment decision (e.g.,
  flagging an employee record as an anomaly in a way that feeds a disciplinary
  or performance process), that specific use could cross into high-risk
  territory — this depends on customer usage, not just QAVA's own intended
  purpose, and the EU AI Act's "provider" vs. "deployer" roles would need
  separate analysis (InfoBeans as provider of the AI capability vs. the
  customer as deployer who decides how outputs are used). (b) The 2024 EU AI
  Act Annex III test-automation/QA space is not a use case directly named in
  Annex III, which leans toward out-of-scope for QAVA's primary function, but
  this is not dispositive.
- **Application-date uncertainty:** secondary sources disagree on the current
  applicability date for Annex III high-risk obligations — one citing an
  earlier **2 August 2026** date, another citing a later **2 December 2027**
  date reportedly resulting from a "Digital Omnibus" postponement. **This
  must be verified against the Official Journal text of Regulation (EU)
  2024/1689 and any amending instrument before stating a compliance deadline
  in the final document** — do not state either date as settled without that
  check.
- **Human-in-the-loop does not remove high-risk classification** — per the
  sources, "a human makes the final [employment] decision" does not by itself
  take a system out of Annex III point 4 if the AI materially informs the
  decision.

**Source:** Regulation (EU) 2024/1689 Annex III (not independently re-fetched
this pass — summarized via McCann FitzGerald, Lewis Silkin, Slaughter and May,
Knowlee.ai commentary, several of which are vendor/law-firm blogs rather than
the Official Journal text) — checked 2026-11-05. **This entire section needs a
direct read of the Official Journal text and ideally outside counsel input
before the final document states any EU AI Act conclusion, even a preliminary
one, to a customer.**

---

## 9. Summary table for quick reference in the main document

| Topic | Status / key fact | Confidence | Needs re-verification before citing externally |
|---|---|---|---|
| Art. 3 territorial scope | Per-activity test; non-EU processor can be caught via a caught controller's targeting | Medium (EDPB Guidelines, secondary-sourced) | Yes — fetch EDPB PDF directly |
| Controller/Processor roles | Customer = likely Controller, InfoBeans = likely Processor; joint-controllership risk around knowledge-sharing | Low–Medium (fact-specific, not a legal conclusion) | Yes — per-customer legal review |
| Art. 28(3) DPA content | 8 mandatory elements incl. sub-processor flow-down (relevant to multi-LLM-provider stack) | Medium (vendor-summarized, text is stable) | Yes — pull EUR-Lex Art. 28 verbatim |
| EU-US DPF | Still in force; survived one court challenge (Sept 2025); new 2026 FTC-related pressure is unresolved and actively evolving | Low on the 2026 development (thin/secondary sourcing) | Yes, urgently — re-check immediately pre-publish |
| India transfers | No adequacy decision exists; SCCs + TIA required for any InfoBeans-India touch of EU personal data | High (consistent across sources) | Light — confirm against Commission's live list |
| 2021 SCCs / TIA | Clause 14 TIA is mandatory, must be documented, not a one-time signature | Medium-High | Light |
| UK IDTA/TRA | Parallel UK mechanism since March 2022; own adequacy list and TRA | Medium | Light |
| Data subject rights | Processor's job is to assist controller (Art. 28(3)(e)); technical capability questions belong in main-doc Section 8, answered from code evidence | High (statute is clear) | No |
| DPIA / Art. 35 | 9-criteria test; QAVA's AI + HCM/SCM data use plausibly meets 2+ criteria in some engagements — per-customer judgment, not platform-wide | Medium (criteria list is well-established, QAVA-specific application is this document's own analysis) | Yes — pull WP248 rev.01 verbatim |
| Art. 27 EU representative | Likely required if InfoBeans (as processor) is independently caught by Art. 3(2) | Low-Medium (fact-specific) | Yes — per-relationship legal analysis |
| Breach notification | Processor→controller: "without undue delay," no fixed hour deadline in the statute itself; contract DPA terms often add a specific hour window | Medium (one contested sub-detail on clock-start) | Yes — EDPB Guidelines 9/2022 direct check |
| EU AI Act Annex III | QAVA's core function plausibly outside the employment high-risk category on a plain reading; NOT a legal conclusion; applicability date itself disputed in secondary sources | Low (preliminary, explicitly flagged) | Yes — Official Journal text + counsel |

**End of evidence file.** All content above is raw research material with
explicit confidence/verification flags — the main document's Section 8 should
quote the "requires confirmation from qualified legal counsel" framing
throughout, per the task's own instruction not to present a legal opinion as
a compliance conclusion.
