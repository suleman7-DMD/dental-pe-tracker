# Chicagoland Dental · research handoff

**Start with the [follow-up record](quality/2026-12-20-followup/README.md) for work since the original recovery.** The sections below preserve the initial edition and its original questions. Use `./directory/run status` for the active revision and the current [operator instructions](README.md) for fresh research lists.

**Session A owns evidence and the physical directory.** Session B has a [separate product brief](OPPORTUNITY.md) and owns the [frontend](https://github.com/suleman7-DMD/dental-pe-nextjs). The common goal is to help a dentist choose where to live, look for work and investigate a market. Keep improving the directory while the frontend evolves. Use [the operator guide](README.md) for commands.

You have broad creative control. Revisit the geography, thresholds, sources, matching rules, queue ordering, tools and even architecture when the evidence warrants it. They are starting hypotheses. Try alternatives on copies, compare who enters and leaves, and inspect hard cases for false inclusions and exclusions. Keep enough history to revisit a decision. Favor actual usable contacts over any target count.

## Latest data handoff · 21 December 2026, 14:59 UTC

Supabase revision `ba2829a692bf670ea807283281542974064b610943cd4fc6784c9bc5341a5a25` added 294 notes and revised two across 89 watched offices. Of these, 59 received their first note. The [live readback](quality/2026-12-20-followup/office-review-readback.json) matched 6,278 notes at 2,218 of 3,160 watched offices. The 62 optional offices retain 110 notes. See [pass 25](quality/2026-12-20-followup/README.md#25-office-policies-teams-and-patient-contacts) for the evidence and checks.

- Three new practice links and the Devon Avenue suite correction kept all office IDs, phone numbers, pins, legacy links and active job matches intact. Recheck the active revision and both website scopes before the next release.
- Follow up on the Irving Park Road tenant, the Burbank and North Riverside practice names and the Olympia Fields patient line. Keep the four new contact cautions and prior holds until the relevant office clarifies them. A shared number alone cannot establish a sale or closure.
- Check individual plans against the treating dentist and branch. The new Shorewood support evidence applies at practice level. Employment, local ownership and clinical schedules require separate evidence.

## Previous data handoff · 20 December 2026, 20:12 UTC

The active Supabase revision at publication was `116bf233845b68f1ad2623d7095679aa8741c1412884cb363524c97c88eb9de0`. The [website readback](quality/2026-12-20-followup/practice-evidence-readback.json) matched all 3,160 watched offices plus 62 optional offices. [Pass 24](quality/2026-12-20-followup/README.md#24-practice-evidence-and-visual-search) documents sources, release checks and limitations. In the watched area, 5,984 observations cover 2,159 offices. Of 208 newly covered offices, 154 have only an Illinois equipment record. The remaining 1,001 offices have no current observation. Other evidence can still be available.

The [coordinated frontend release](https://github.com/suleman7-DMD/dental-pe-nextjs/commit/cb78b9201185c9fa6ee468ee9a0604bc570af16c) added [Quick searches](https://dental-pe-nextjs.vercel.app/?sheet=quick), map highlights and a narrow public job citation format. Hiring Now uses the separate employment feed. All 32 published ads retained their bindings. Check dates and the original employer before acting on any opening.

1. Recheck production and both scopes before building. Preserve contact IDs, old office links and the append-only journals. Check the active contact binding on each observation. See the [operator guide](README.md) for the private graph and job URL preflight.
2. Prioritize practice policies, staffing and mentoring at thinly documented offices. The [scope counts](quality/2026-12-20-followup/practice-evidence-checks.json) separate 10 local mentorship statements from 29 group leads. Recheck ad availability independently. Ask about shared clinical days and 2027 eligibility before treating a lead as a fit.
3. Recheck the 105 contact cautions, especially Sugar Grove, the Addison appointment line and the Aurora suite. Keep prior holds until adult general appointments at those contacts can be substantiated. Do not replace a visible appointment line from structured website metadata alone.
4. Investigate shared recruiting links using separate practice or organization disclosures. The graph is a research aid and cannot publish. Of 182 watched offices with support evidence, 123 have local brands. An office without support evidence still needs its own ownership research.
5. Keep the held-out plan separate. Repeat tests, compare against the immediate predecessor and validate the active revision, old links, profiles, job bindings and both website scopes on every release. The older handoffs describe their own editions.

## Previous data handoff · 20 December 2026, 18:49 UTC

The live edition was `47e5d0e68f9cc3fc2d80d85fde3ed252e5ea567cb13fd2ab264c1373bf857a23`. [Readback](quality/2026-12-20-followup/consolidation-readback.json) matched 3,160 watched locations plus 62 optional contacts. See passes 22–23 in the [follow-up log](quality/2026-12-20-followup/README.md) for the actual changes, checks and evidence. The 5,412 watched observations cover 1,951 contacts, leaving 1,209 without a note. Evidence gaps, contact cautions and the separate omission study are different measures.

1. Read the current revision and use the matching run. Check the website and regenerate the handoff with the commands in the [operator guide](README.md). Continue in the tracker only. Keep existing office IDs, exceptions and job bindings intact. Never stage raw research, personal material or a working cache.
2. Start with the private intake queue on the original machine and the 98 live cautions. Confirm appointments at the held Lincoln Avenue, Hickory Hills and South Holland contacts before reinstatement. Lockport has an explicit consolidation notice. Keep its two destinations separate. Review the dental tenant at Fox Valley, the Lincolnwood contact, 7851 Ogden and the two Magic Smiles phone lines. A leasing ad or another location on a group website cannot establish a closure.
3. Check any new contact against the [journal](reviews.jsonl) and recheck branch-specific notes after address, name or domain changes. Restore excluded sites only after a clean recheck. Preserve the historical reasons in the release record. The remaining equipment proposals are unapproved. A registration count gives no workload or chair count.
4. Re-run tests, compare the edition against the live predecessor, and separately verify status, both website scopes, notes and links after publication. The [aggregate check](quality/2026-12-20-followup/consolidation-checks.json) is reproducible with the command in the follow-up log. The initial data, earlier audit and coverage study below are historical.

## Where the original run ended

- [Live directory](https://dental-pe-nextjs.vercel.app/) · [Map](https://dental-pe-nextjs.vercel.app/map) · [About this release](quality/2026-12-20/release.json). The 2026-12-20 UTC edition is `d3ac15b539fb1a14492548a8db965b975e65deafc0d884398d4436a26746541d`. The frontend was deployed at `df2c544`. Check the current revision before working. Local Chicago time was still December 19 during publication.
- 3,167 main offices had phones and map points, 2,442 had websites. Evidence grades were 2,402 office website, 509 reviewed and 256 matching records. 240 of 269 watched ZIPs contained a published office. The optional six ZIPs added 62 offices for 3,229 total. Six nearby codes are outside the original denominator.
- 3,212 dated notes were visible on 1,610 main offices. There were 865 individually curated observations and 2,347 marked website summaries. An additional 1,557 offices had no such note. Some still have plan, team or resource evidence. 300 had no enriched profile at all. Across both scopes the journals contain 1,511 office decisions, including revisions, and 875 curated notes. One office can have multiple notes.
- 18 plan documents yielded matches at 2,233 main offices before frontend screening. The public site suppressed 121 conflicting entries at 88 offices, leaving 2,227 offices with a visible listing. This is a dated contact match, subject to plan, age, clinician and year.
- Counts refer to physical sites offering routine adult general care, including mixed practices. Candidate totals, providers, dentists, addresses, branches, brands and plan contacts differ. A presumed market of 3,500–4,000 implies a simple count gap of 333–833 if the scope is identical. The true number of missing offices remains unknown.

## What the quality checks mean

The [first draw](quality/2026-12-19/score.json) found public support on all five checks for 189 of 200 listings. The later [400-office draw](quality/2026-12-20/score.json) was frozen on edition `d3213780…`, with 3,168 watched offices. Its [rubric](quality/2026-12-20/manifest.json) and [individual findings](quality/2026-12-20/decisions.jsonl) are preserved.

**390/400 passed all five checks** for identity, address, phone, general dentistry and evidence of operation. Of the passes, 305 had practice evidence and 85 used records. Two contradicted the listing and eight were inconclusive. All ten counted against the 97.5% result. The Wilson interval of 95.46–98.64% covers sampling variability only. This was an internal review with potential source overlap. It cannot establish independent truth, working phone lines, hiring, accepting patients, exact coordinates or market completeness. Use an independent reviewer and a fresh draw for the next estimate. Never retroactively rescore fixes.

After freezing that draw, 89 watched display names and 12 address strings changed, among other edits. Olympia Fields Family Dental uses Governors Drive. Dr. Stasiulis in Elmhurst uses York Street. Two uncertain brand names were revised. Frankfort Implant Dentistry was withheld because routine general intake was unclear. A hold does not assert closure. The final edition has no new audit score.

In the [separate benchmark](quality/2026-12-20/release-benchmark.json) the old visible directory matched 721 of 1,182 unique usable Solstice general dental contacts by compatible address and phone. The release matched 916, or 77.5% versus 61.0%. At building level 1,084 matched, which can include other tenants. The [audited edition](quality/2026-12-20/benchmark.json) had one more match. Keep this source independent or explicitly retire it as a benchmark before following its individual misses. It represents one plan with its own errors.

## First work session

1. Confirm the published hash, run the offline tests and regenerate `handoff`. Use the current operator folder or a fresh run. Start at the top of `locations.csv`. The 26 specific cautions are public, next to the phone and directions. Five came from unresolved audit cases. Try new branch evidence first. Leave the warning visible if all that changed was the search query. Respect the user's authorization boundary for any external contact.
2. Work the separate `evidence` and `--discover` queues, especially thin ZIPs, recent business registrations and branches missed by the crawler. At release the watched queues had 51 evidence leads, 292 conflicts, 544 unconfirmed candidates, 759 overlaps and 134 branch discoveries. Many refer to existing offices or other services. Do not add those numbers together as a missing-office estimate.
3. For every confirmed contact, collect a minimum dossier in the same pass. Save individual links, observed date, scope, and a question for any important uncertainty. Preserve valuable negative evidence such as a clear statement excluding HMO plans. An absent web page or no search result proves little.
4. Apply small batches, inspect the change set, test and publish. Check actual public contacts, source dates, notes, labels, pins and removals after reading the published edition back. Keep a ledger of newly found, corrected, merged and withheld sites, each with a reason. Leave a short handoff with open IDs and source dates.

| Start here | Question |
|---|---|
| [Grand Michigan](https://dental-pe-nextjs.vercel.app/directory?office=iema-9167768) | 30 N Michigan Suite 1420 or 535 N Michigan Suite 202? |
| [Waldman](https://dental-pe-nextjs.vercel.app/directory?office=iema-9089376) | 437 W Prospect or 999 N Elmhurst with the same phone? |
| [Ivory in Kenwood](https://dental-pe-nextjs.vercel.app/directory?office=branch-ivory-kenwood) | Which entrance, 1040 or 1042 E 47th? The practice's pages differ. |
| [Dr. Montes](https://dental-pe-nextjs.vercel.app/directory?office=iema-9138942) | Is Suite 1209 the current patient office for this number? |
| [AllPro](https://dental-pe-nextjs.vercel.app/directory?office=iema-9206392) | Which name does Suite 416 use with patients today? |

The first three empty ZIPs with candidate packets are 60428 (`434c49ae08d591b3`), 60466 (`3328692041c105e2`) and 60511 (`dfeac3f58d371b6f`). The remaining unmarked zeroes are 60037, 60151, 60165, 60203, 60421, 60425, 60469, 60476, 60484, 60512, 60539 and 60541. Check postal use, entrances on neighboring ZIP borders, health centers and a town-by-town search. The other 14 empty codes have PO box or unique postal markers. An empty ZIP might genuinely lack an office.

## What worked and where it failed

| Useful approach | Failure to look for |
|---|---|
| Start at a fixed Illinois dental equipment facility. Join a patient-facing site, current plan and registry records by physical street, compatible suite and phone. | Equipment can stay registered after a move. Dentists can bill in several places. A general license alone cannot establish the services offered at a branch. |
| Normalize directional prefixes, local grid addresses and suite tokens. Compare other tenants in the building. Use a separate practice page or booking line for shared contacts. | Counting one per building erases real offices. Counting every dentist, phone, suite spelling or alternate name creates duplicates. A fax can look like a second line. |
| Follow a branch’s booking and service pages, practice transitions, multilingual locators, municipal updates and dated plans. Cache once and send only hard cases to targeted research. | Group footers repeat all locations. Closed brand listings can survive a transfer. A page may redirect to another city. PDFs indexed recently can describe a much older plan year. |
| Preserve original Data Axle rows privately. Resolve against fresh external evidence. Retain a hold by contact and ID when aliases return. | Different exports repeat individual professionals and offices. Old normalized brands, staff estimates, revenue, ownership and unsourced narratives polluted the app. Raw exports can produce leads without becoming the directory. |
| Prefer county and national address points. Label variants and estimates and inspect conflicts. | 502 primary pins are marked estimates, including 228 Census ranges. Even a building match cannot guarantee a suite entrance. Avoid ZIP-center fallbacks. |
| Save the reason for disagreement and show a specific caution. Use separate accuracy and discovery checks. | Automated flags often have a good explanation. All 137 flagged published rows across both scopes had a dated review. A review can still leave uncertainty. |

## The minimum dossier and the next research opportunities

First record a patient-facing practice name or an identified dentist, service scope, street and unit, city, ZIP, working public contact evidence, site if available, source and date, position quality and any discrepancy. Then try for one useful employer or patient-care observation with an original link. Keep the stable office ID through verified continuity. Recheck the contact binding after any transfer.

| Dimension | Best next evidence and limits |
|---|---|
| Insurance and FFS | Capture actual office wording, plan or product, in-network versus claims submission, covered ages, exclusions, membership, scope and date. 697 main offices have payment notes. 26 of 48 FFS-tagged offices also mention participation. A provider directory can corroborate the contact while being wrong about payment. No inference of revenue or payer mix. |
| Community sites and FQHCs | Start with [HRSA Find a Health Center](https://findahealthcenter.hrsa.gov/), verify the service site and organization status, then verify adult dental services, eligibility and branch address with the operator. Distinguish an FQHC, look-alike, other nonprofit, teaching clinic and general sliding-fee offer. |
| Practice structure | Separate number of sites, office-specific dentist roster, owner, associate, visiting specialist and support relationship. A single roster name cannot establish a solo practice. Use a dated staff page and explicit role text. |
| Branded and locally branded DSOs | Trace brand locator, legal entity, practice announcement, support company partner list, careers posting and transaction disclosures to the same branch. Keep ownership and management support distinct. Document locally branded affiliations neutrally. Shared web vendors, redirects, registered agents and recruiting systems are leads. Avoid guessing independence by exclusion. |
| Volume and capacity | Look for dated visits per period, hours, provider days, advertised workload, actual or planned operatories and explicit hiring activity. Keep each observable separate. Use a high-volume classification only with a defined unit and defensible direct evidence. A permit for chairs describes a plan. |
| Openings and job leads | Follow permits, branch announcements, local news and exact job requisitions. Capture opening, acquisition, rebrand and relocation separately. A registration issue date, careers link or hiring post may predate patient operation. Track job expiry and location, duties, schedule, compensation basis and benefits only when published. |

## Remaining engineering and product work

- **Independent coverage measurement.** Assemble a blinded, external sample of blocks or towns, enumerate offices independently and match back both ways. Stratify by city, rural fringe, multi-tenant towers, source grade and thin areas. Keep a separate uniform draw for a headline rate. Distinguish incorrect inclusions, misses, duplicate locations, old brands and bad pins.
- **Freshness.** The release is a snapshot. Rechecking the site reads new publications. It does not recrawl the web. Test 2027 insurer rollovers first, refresh required sources before their 45-day publication window, watch note expiry, retrieval dates, failed locators, ownership changes and source schema drift. Build comparisons for profile changes as well as contact changes.
- **Data contamination.** 1,189 main rows used the prior-web path, 128 the prior-check path and 28 the pilot path with corroboration. Continue sampling them. Keep earlier raw history separately. Review the effect of newer `directory_web_checks` and old aliases before removing old code. Do not bulk-sync the old national tables into the current app. Legacy validation currently has one F05 warning and five documentation count differences, separate from this edition.
- **Evidence model.** A topic currently holds one active note per office. Add per-claim links, explicit negative versus unknown, structured organization IDs, relationship dates, clinician roles, confidence and review history as needed. New fields should tolerate older clients. Continue distinguishing dated facts from private research suggestions.
- **Operations.** The full public response is about 4 MB before compression. Measure client memory, transfer, stale reads and deploy limits. Consider separating summary rows from detail evidence while keeping atomic revisions and search. Test concurrent edits, rollback, expiry, source failures, geographically uneven losses and release-to-release link stability. Archive private caches safely. Review source terms and attribution before wider redistribution.
- **Application handoff.** Session B owns simpler recommendations, categorical pins, commute comparison, market context, mobile accessibility, saved searches and privacy. Personal notes and stages are browser-local and can be lost when site data is cleared. The deployed road graph estimates static travel time. Census geography and resident estimates have uncertainty. Coordinate optional data fields without tying either session to the other's release schedule.

The code, sources, audit decisions and release counts are in this repository. Private run folders, data exports, caches, credentials and personal notes stay outside Git.
