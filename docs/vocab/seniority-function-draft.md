# Seniority and job-function vocabulary — DRAFT

> **Status: DRAFT — awaiting owner approval.** No global authority exists for seniority or
> job function, so the app ships a draft list the owner approves (decision-log **#74**).
> Until the owner's approval is recorded in `docs/decision-log.md`, **P0-S12 T06 stays red**
> ("Owner gate", decision-log #223). This file is **not loaded anywhere** until approval.
> Never guess: open points go to the owner in one batch (§5).

## 1. Sources

All accessed **2026-12-03** unless noted.

| # | Source | URL | What it gives us |
|---|--------|-----|------------------|
| S1 | ESCO — "What is ESCO?" (European Commission) | https://esco.ec.europa.eu/en/about-esco/what-esco | ESCO is a multilingual classification: 3,039 occupations, 13,939 skills, 28 languages; preferred terms + synonyms per concept. ESCO has **no seniority dimension** — seniority is not an ESCO facet. |
| S2 | ESCO and complementary instruments (EC PDF) | https://esco.ec.europa.eu/system/files/2021-07/06be5204-ef8c-4418-916c-b0a99020d11e06_ESCO_and_complementary_instruments.pdf | ESCO's three pillars (occupations / skills / qualifications); facets and tags: occupations are tagged with **ISCO-08** (ESCO = 5th detail level under ISCO), **NACE** sectors and **ISCED Fields of Education and Training**. Job function in ESCO = occupation + sector tag, not a separate axis. |
| S3 | ISCO-08 Vol. 1, Structure and descriptions (ILO, EN PDF) | https://webapps.ilo.org/ilostat-files/ISCO/newdocs-08-2021/ISCO-08/ISCO-08%20EN%20Vol%201.pdf | Skill **level** = function of complexity/range of tasks; four skill levels. Table 1 maps major groups to levels (e.g. major group 2 Professionals → 4; 3 Technicians → 3; 4–8 → 2; 9 Elementary → 1); Table 2 maps levels to ISCED-97. All ISCO codes quoted below were read from this PDF (downloaded HTTP 200, 3.8 MB, 2026-12-03). **ISCO skill levels grade the occupation, not the incumbent — they are not a seniority scale.** |
| S4 | ILOSTAT — ISCO concepts and definitions | https://ilostat.ilo.org/methods/concepts-and-definitions/classification-occupation/ | ISCO history/principles; a job = tasks and duties performed by one person; skill level and skill specialization are the grouping criteria (ISCO-88 onward). |
| S5 | O*NET 30.1 Data Dictionary — Job Zone Reference (U.S. DOL, CC BY 4.0) | https://www.onetcenter.org/dictionary/30.1/text/job_zone_reference.html (raw: https://www.onetcenter.org/dl_files/database/db_30_1_text/Job%20Zone%20Reference.txt, downloaded 2026-12-03) | Five Job Zones = occupational **preparation** (experience + education + training): Z1 Little or No Preparation (SVP <4.0), Z2 Some Preparation (4.0–<6.0), Z3 Medium Preparation (6.0–<7.0), Z4 Considerable Preparation (7.0–<8.0), Z5 Extensive Preparation (≥8.0). Like ISCO, a property of the **occupation**, not of a person's tenure. |
| S6 | schema.org `JobPosting` | https://schema.org/JobPosting | `occupationalCategory` prefers a taxonomy term (O*NET-SOC, ISCO-08 "or similar"); `employmentType` covers full-time/part-time/contract/temporary/seasonal/**internship**. **There is no seniority property** in the public job-posting schema — seniority today lives only in free-text titles. |
| S7 | LinkedIn experience-level buckets (idea only — third-party description; LinkedIn was **not** scraped or accessed) | https://slategit.com/blog/linkedin-experience-level-filter-students-misclassified | The recruiter filter buckets: **Internship, Entry level, Associate, Mid-Senior level, Director, Executive**, assigned from title text + employment type + dates. Marked **unofficial** (LinkedIn's own help page was not reachable); used as an idea only, per handoff 03. |
| S8 | Paygrade, entry-level job-ads study (36,963 US ads, snapshot 2026-11-03, CC BY 4.0) | https://www.paygradecareers.com/studies/entry-level-jobs | Empirical level markers found in real titles: entry = intern, co-op, apprentice, student, junior, entry level, new grad, graduate, early career, grade I; senior-or-above = senior, staff, principal, lead, grade III+, or a people-management title. 48% of titles name no level at all. |
| S9 | ApplyCandid, experience required by entry-level titles (1,756 postings, snapshot 2026-10-12, CC BY 4.0) | https://applycandid.com/blog/entry-level-jobs-requiring-experience | Shows marker ambiguity: "new grad" asked 2+ years only 2.3% of the time, "junior" 11.0%, "associate" 19.9% — `Associate` is the most ambiguous level word in public data. |

**Key research findings.** (1) No open taxonomy encodes seniority: ESCO, ISCO-08 and O*NET all
grade the *occupation* (ISCO skill levels 1–4, O*NET Job Zones 1–5 measure preparation/complexity
of the job), and schema.org `JobPosting` has no seniority field. Seniority in public data exists
only as title keywords (S8, S9) and proprietary buckets (S7). (2) Job function in the open world
= the occupation itself, grouped by ISCO-08 (ESCO occupations sit under it as a 5th level, S2);
therefore §3 maps function items to ISCO-08 groups rather than inventing a parallel taxonomy.
(3) Consequence: every seniority item in §2 maps to `none` by design; the ISCO/O*NET columns in
§3 are the only authority mappings we can honestly offer.

## 2. Seniority list (proposed)

Order is the intended ladder, lowest first. `sen_id` is the proposed storage id. Authority
mapping is `none` for every item — no open authority expresses incumbent seniority (§1, finding 1);
where a near-concept exists it is named with its caveat.

| # | sen_id | English label | Definition | Aliases | Authority mapping |
|---|--------|---------------|------------|---------|-------------------|
| 1 | `intern` | Intern | A temporary learning position inside a function; the person is typically still in education. | internship, trainee, co-op, apprentice¹, student | none — closest: schema.org `JobPosting.employmentType=INTERN` (S6), an **employment type**, not a seniority level |
| 2 | `entry` | Entry level | First professional role in the function; no or minimal prior professional experience. | entry-level, new grad, new graduate, graduate, graduate program, early career | none (S7 bucket "Entry level" as idea) |
| 3 | `junior` | Junior | Below the function's independent-practice bar; works with supervision; more than entry in some orgs, equal to it in others (S9). | jr, junior {function} (e.g. "junior analyst") | none |
| 4 | `mid` | Mid-level | Independent practitioner; beyond junior, not yet senior; often left unnamed in titles (48% of ads name no level, S8). | intermediate, mid-level, grade II | none (S7 bucket "Mid-Senior level" merges mid and senior) |
| 5 | `senior` | Senior | Deep experience in the function; fully autonomous; guides or reviews the work of others. | sr, senior {function}, grade III+ | none |
| 6 | `staff` | Staff | High-level individual contributor above senior (tech-industry convention); scope beyond one team, no people management. | staff {function} | none (S8 marker list) |
| 7 | `principal` | Principal | Top individual-contributor tier above staff/senior; organization-wide technical authority; see edge case E2. | principal {function} | none (S8 marker list) |
| 8 | `lead` | Lead | Leads a team, project or workstream within a function; may or may not carry people management; see edge case E7. | team lead, tech lead, workstream lead | none |
| 9 | `manager` | Manager | Accountable for people and/or delivery; first people-management tier in most ladders; see edge case E9. | {function} manager, mgr, supervisor² | none — note ISCO-08 major group **1 Managers** classifies people whose *occupation* is managing (S3); it is evidence of the overlap, not a mapping of this level |
| 10 | `head` | Head | Leads one whole function or department ("Head of {function}"); see edge case E1. | head of {function}, department head, general manager³ | none |
| 11 | `director` | Director | Manages managers or a large function area; above manager, below VP in most corporate ladders; see edge case E6. | director of {function}, senior director | none |
| 12 | `vp` | Vice President | Senior corporate officer tier below the C-suite; exists mainly in large corporate structures; see edge case E5. | VP, SVP, EVP | none |
| 13 | `executive` | Executive (C-level) | Highest decision-making tier of an organization (CEO, CTO, CRO…); see edge cases E4 and E3. | chief {x} officer, CxO, C-level, executive | none |

¹ "Apprentice" also names a contractual training scheme in several EU countries — flagged, not assumed.
² "Supervisor" is a distinct tier in retail/trades ladders; merged here pending owner Q1.
³ Only when "general manager" names the top of a unit; the same words also name ordinary store managers.

## 3. Job-function list (proposed)

ISCO-08 codes below were read from the official ISCO-08 Vol. 1 PDF (S3) on 2026-12-03.
Multilingual aliases: ESCO carries preferred terms and synonyms in 28 languages (S1) — the
per-item non-English aliases are deliberately **left blank (UNVERIFIED)** because reading them
requires an ESCO API key the project does not have yet (owner question Q2/Q6); they are to be
filled from ESCO after approval, never from memory.

| # | fun_id | English label | Definition | Aliases | Non-English aliases (ESCO) | Authority mapping |
|---|--------|---------------|------------|---------|----------------------------|-------------------|
| 1 | `software_engineering` | Engineering (Software) | Designing, building, testing, operating software systems and services. | software development, SWE, programming, dev, backend, frontend, full-stack | — | ISCO-08 **25 Information and Communications Technology Professionals** (unit: **2512 Software Developers**, 2513 Web and Multimedia Developers, 2514 Applications Programmers); O*NET zone: none (per-occupation) |
| 2 | `data_analytics` | Data & Analytics | Collecting, modeling, analyzing data; ML, BI, statistics work. | data science, data science, analytics, BI, business intelligence, machine learning, statistics | — | partial: ISCO-08 25 (**2521 Database Designers and Administrators**); no ISCO unit group for "data scientist" → else `none` |
| 3 | `engineering_physical` | Engineering (Physical) | Design and build of physical systems, products, structures, processes. | civil, mechanical, electrical, industrial, chemical, production engineering | — | ISCO-08 **21 Science and Engineering Professionals** (214 Engineering Professionals excl. Electrotechnology — 2141 Industrial and Production Engineers, 2142 Civil Engineers, 2144 Mechanical Engineers, 2145 Chemical Engineers; **216** Architects, Planners, Surveyors and Designers incl. 2165 Cartographers and Surveyors) |
| 4 | `it_operations` | IT Operations & Support | Running infrastructure, networks, endpoints; internal IT help. | sysadmin, SRE, DevOps⁴, IT support, helpdesk, network administration, desktop support | — | ISCO-08 **35 Information and Communications Technicians** (351 ICT Operations and User Support Technicians); **252 Database and Network Professionals** (2522 Systems Administrators, 2523 Computer Network Professionals) |
| 5 | `product` | Product Management | Owning what a product does and why; discovery, roadmap, requirements. | product management, product owner⁵, product manager, TPM⁵ | — | none (no ISCO/SOC concept for the role as such) |
| 6 | `design` | Design | Shaping how products and communications look and work (UX/UI, graphic, industrial). | UX, UI, user experience, graphic design, product design⁵, visual design | — | partial: ISCO-08 **2166 Graphic and Multimedia Designers**, 2163 Product and Garment Designers; UX design has no ISCO unit → else `none` |
| 7 | `marketing` | Marketing | Growing demand and brand: campaigns, growth, content marketing, market research. | growth, brand, demand generation, performance marketing, market research (execution)⁶ | — | partial: ISCO-08 **122 Sales, Marketing and Development Managers** (managerial only); no ISCO unit for non-managerial marketing → else `none` |
| 8 | `sales` | Sales | Selling products or services; account ownership and closing. | account executive, account management⁶, business development⁶, retail sales, B2B, B2C, SDR | — | ISCO-08 **33 Business and Administration Associate Professionals** (332 Sales and Purchasing Agents and Brokers — 3321 Insurance Representatives, 3322 Commercial Sales Representatives) and **52 Sales Workers** (522 Shop Salespersons — 5221 Shopkeepers, 5222 Shop Supervisors, 5223 Shop Sales Assistants; 523 Cashiers and Ticket Clerks) |
| 9 | `finance_accounting` | Finance & Accounting | Managing money: accounting, controlling, treasury, financial analysis, audit⁶. | accounting, controlling, treasury, FP&A, financial analysis, bookkeeping | — | ISCO-08 **241 Finance Professionals** (2411 Accountants, 2412 Financial and Investment Advisers, 2413 Financial Analysts); managerial: **1211 Finance Managers** |
| 10 | `people_hr` | People / HR | Hiring, employment, compensation, development of staff. | HR, human resources, recruiting, talent acquisition, people operations, payroll | — | ISCO-08 **242 Administration Professionals** (2423 Personnel and Careers Professionals, 2424 Training and Staff Development Professionals); managerial: **1212 Human Resource Managers** |
| 11 | `legal` | Legal | Legal counsel, compliance, contracts, litigation. | counsel, lawyer, attorney, compliance, paralegal⁶ | — | ISCO-08 **261 Legal Professionals** (2611 Lawyers, 2612 Judges); no ISCO unit for in-house counsel as such — mapped by content |
| 12 | `customer_support` | Customer Service & Support | Serving existing customers: help, tickets, success, field service. | support, customer success, servicing, call centre, client services⁶ | — | ISCO-08 **42 Customer Services Clerks** (422 Client Information Workers — 4222 Contact Centre Information Clerks, 4225 Enquiry Clerks, 4226 Receptionists) |
| 13 | `operations_logistics` | Operations, Manufacturing & Logistics | Producing and moving goods; facilities, supply chain, warehousing. | manufacturing, production, supply chain, procurement, warehouse, facilities | — | partial: ISCO-08 **13 Production and Specialized Services Managers** (1321 Manufacturing Managers), **1420 Retail and Wholesale Trade Managers**, 3331 Clearing and Forwarding Agents; shop-floor work → major groups **7 Craft and Related Trades Workers** and **8 Plant and Machine Operators and Assemblers** (S3, Table 1) |
| 14 | `office_admin` | Administration & Office Support | Clerical and executive-office work. | admin, secretary, office manager⁶, assistant, clerical, reception⁶ | — | ISCO-08 **41 General and Keyboard Clerks** (412 Secretaries (general), 4120) |
| 15 | `media_content` | Media, Content & Communication | Creating written, audio, visual content; journalism, translation. | content, copywriting, journalism, communications⁶, PR⁶, translation, linguistics | — | ISCO-08 **264 Authors, Journalists and Linguists** (2641 Authors and Related Writers, 2642 Journalists); **265 Creative and Performing Artists** (2651 Visual Artists, 2655 Actors, 2656 Announcers) |
| 16 | `health_medicine` | Health & Medicine | Clinical and health-professional work. | nursing, medicine, medical, care, clinical, pharmacy⁶ | — | ISCO-08 **22 Health Professionals** (221 Medical Doctors — 2211 Generalist, 2212 Specialist; 222 Nursing and Midwifery Professionals — 2221 Nursing, 2222 Midwifery) |
| 17 | `education_training` | Education & Training | Teaching and instructional work. | teaching, teacher, professor⁷, lecturer⁷, tutoring, training delivery | — | ISCO-08 **23 Teaching Professionals** |
| 18 | `construction_trades` | Construction & Skilled Trades | Building, repairing, installing with hands or machines. | trades, carpentry, plumbing, electrical work⁶, masonry, welding, driver⁶ | — | ISCO-08 major groups **6 Skilled Agricultural, Forestry and Fishery Workers**, **7 Craft and Related Trades Workers**, **8 Plant and Machine Operators and Assemblers**, **9 Elementary Occupations** (S3, Table 1) |

⁴ DevOps spans `software_engineering` and `it_operations`; the rule in §4 E11 decides.
⁵ Product owner / technical program manager / product design each straddle two items — E12 applies.
⁶ Straddles another item (sales/finance/legal/support/…); §4 E12 (context decides) applies.
⁷ "Professor" is also a university rank (seniority-ish) — E2/E9 discussion applies.

## 4. Edge cases

General rule (consistent with `ground-truth-guide.md` §6.4 and D27): the **occupation part** of a
title resolves the entity (ESCO label, O*NET where possible); a seniority/level word in the title
makes it `value_narrower` and is captured **separately** in the new seniority field; when the
marker is ambiguous or contradicts the rest of the title, seniority is recorded as **unknown** —
we never guess. Function is always derived from what the person *does* (the occupation noun),
never from a seniority word alone.

| # | Case | Seniority or function? | Overlap / why it's hard | Proposed handling |
|---|------|------------------------|--------------------------|-------------------|
| E1 | **Head of X** ("Head of Engineering") | Both, inseparable | "Head" is a seniority tier (= Director, some orgs higher) **and** implies management function for X. | seniority = `head`; function = X's function (`engineering`), people-management implied by `head`, not added as a function item. "Head of" + non-function (e.g. "Head of Office") → function from context, else `none`. |
| E2 | **Principal** | Seniority, sometimes function | Seniority tier above senior/staff (S8); but "Principal" alone in law/consulting means partner-rank, and "Principal" in US schools means the head of a school (→ `head` + `education_training`). | seniority = `principal` when followed by a function noun ("Principal Engineer"); standalone or school context → seniority unknown, route to owner; never map to function. |
| E3 | **Intern** | Seniority + employment type | `intern` is seniority item 1, but in schema.org/Google it is an **employment type** (S6), and a "paid intern" still has function. | seniority = `intern`; function from the occupation noun ("Software Engineering Intern" → `software_engineering`); employment type, if ever modeled, stays a separate axis (owner Q3). |
| E4 | **Chief** | Seniority (executive tier) — a trap | "Chief Executive Officer", "Chief of Staff", "Editor-in-Chief", "Chief Petty Officer": only the CxO reading is C-level; "Chief" alone has no function at all. | seniority = `executive` only for the `Chief {Domain} Officer` pattern; "Chief of Staff" → seniority unknown + org context; other idioms resolved as occupations, not via this vocabulary. |
| E5 | **VP** | Seniority tier, function from context | "VP of Sales" carries the function; bare "VP" says nothing about function; startup "VP" titles are inflated (often mid-level in substance). | seniority = `vp`; function only from the `of {X}` phrase or job description; no inflation correction in v1 (owner Q4). |
| E6 | **Director** | Both, and a false-friend | "Director" is a seniority tier, **and** ISCO-08 major group 1 (Managers) treats directors' occupation as management; "Director" is also a film/theatre occupation (`media_content` per S3 group 265-adjacent titles) and an org-board role. | seniority = `director`; if the org is creative/film or the title is "Film Director", treat occupation as `media_content` and seniority unknown; no ISCO "mapping" of the seniority level (it is not one). |
| E7 | **Lead** | Seniority, function-implicit | "Lead" means lead-of-something; like "Head" it implies both a tier and people/project ownership inside the function (S8 counts it senior). | seniority = `lead`; function from the occupation noun ("Engineering Lead" → `software_engineering`); "Lead" alone → seniority `lead`, function unknown. |
| E8 | **Associate** | Ambiguous on purpose | Worst offender (S9): "Research Associate" (junior), "Associate Professor" (senior rank), "Associate" in law/consulting/banking (mid), "associate" in retail (entry worker). Also collides with the `value_narrower`/`related` sense of D27. | default seniority = **unknown** for bare "Associate"; set a level only with the documented patterns ("Associate {Professor/Analyst/Consultant/…}") per function domain; never map Associate → a function. |
| E9 | **Manager** | Both | People-management tier (`manager`) **and** many occupations contain "Manager" as their core noun (Shop Manager 5222, Marketing Manager 122, ICT Services Manager 1330 — S3), i.e. the *occupation* is management. | function = the managed domain; seniority = `manager` (or higher per title); where the whole occupation is managing a unit, that is still captured this way — the vocabulary does not need a "management" function item (owner Q4 confirms). |
| E10 | **Staff** | Seniority vs. noise | "Staff" as a tier (Staff Engineer) vs. the mass noun ("staff nurse", "member of staff", "Staff Administrator") — the latter is not a level. | match only as a prefix to a function noun ("Staff Engineer/Scientist"); any other "staff" → seniority unknown. |
| E11 | **Hybrid function words** (DevOps, SRE, Data Engineer, Product Designer) | Function question | They straddle two §3 items; forcing one loses information. | rule: map to the item matching the *majority of duties* in the posting's description; if undecidable, emit the primary §3 item plus `notes` naming the second item; do not invent compound ids. |
| E12 | **Titles naming the org unit instead of the work** ("Sales & Marketing", "Growth", "People Ops") | Function question | Unit names ≠ occupation names; ISCO groups by work done (S4). | map unit-word → function via the aliases column; if it spans ≥2 items and no duties are given → `none` with `proposed_new_name` per §6.4 of the guide, batched to owner. |

## 5. Open questions for the owner (one batch — answer, don't guess)

1. **Q1 (ladder shape):** keep all 13 seniority items? Candidates to cut: `staff` (US tech only),
   `vp` (corporate only), `mid` (often unstated); split `manager` vs `supervisor`; propose ids.
2. **Q2 (ESCO key):** register an ESCO API key so §3's blank non-English alias columns get filled
   with ESCO's multilingual preferred terms/synonyms (S1: 28 languages)? The lead must not accept
   ESCO's API terms alone (handoff 02 rule).
3. **Q3 (third axis?):** add employment type (full-time/part-time/contract/temporary/seasonal/
   internship, S6) as a separate vocabulary now, or keep internship only as seniority `intern`?
4. **Q4 (management):** confirm management is handled as seniority + managed domain (E9/E5),
   not as a 19th function item; and confirm no title-inflation correction for startup `vp`/`head`.
5. **Q5 (mapping granularity):** ISCO-08 group codes at the levels shown are OK, or must every
   function item also carry an ESCO occupation-concept URI (needs Q2)?
6. **Q6 (languages):** which of ESCO's 28 languages do we pre-fill aliases for (en + ?), and
   which are the "official" non-English aliases — ESCO preferred terms only, or synonyms too?
7. **Q7 (authority honesty):** confirm the design decision that seniority items map to `none`
   (ISCO skill levels and O*NET Job Zones grade occupations, not people — §1 finding 1), so no
   seniority↔zone/level crosswalk is published.
8. **Q8 (storage):** confirm the `sen_id`/`fun_id` slug style and that the approved file's
   SHA-256 is what `std vocab approve` records (#264), keeping P0-S12 T06 red until then.
