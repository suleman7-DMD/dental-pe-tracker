# Second internal contact audit · 20 December 2026

**392 of 400** sampled listings had public support for five fields together. [One discrepancy and seven inconclusive cases](score.json) remain in the denominator. The Wilson 95% interval for this support rate is 96.1%–98.98%. It reflects sampling variation only. Treat both rates and intervals as internal checks. They cannot establish accuracy in the real world.

I froze the [manifest](manifest.json) at edition `da8755be8c43a159d545e726fbd55b5e1c93834b2b3c2df2d10c69a7b959e089`. The selection ranked all 3,169 watched IDs by SHA-256 of the fixed method, edition and ID. The 62 optional nearby offices were outside the population. No replacements, redraws or retroactive credits for fixes. The sample overlaps the [earlier draw](../../2026-12-20/manifest.json) at 40 IDs. All 40 pass these checks. Among the 360 other IDs, 352 pass. Comparing the two headline percentages as an improvement would be misleading.

## What was checked

Each [decision](decisions.jsonl) records the ID, review date, public references, explanation, type of evidence and result for each field under the frozen rubric. There are 934 links across the 400 decisions. Of 301 records with websites I retrieved practice text for 282 in the first online pass. I also searched separately by contact and by street, reviewed primary and indexed practice pages, and looked for changed names, specialties, clinic restrictions, moves and tenants. An inaccessible page alone counted against neither operation nor scope.

| Check | Supported | Contrary | Unresolved |
| --- | ---: | ---: | ---: |
| Practice or general dentist at the site | 398 | 1 | 1 |
| Street, ZIP and compatible unit | 397 | 0 | 3 |
| Office phone or public desk | 399 | 0 | 1 |
| Routine adult general care | 399 | 0 | 1 |
| Evidence of operation | 398 | 0 | 2 |

A public desk can have several functions. For example the Oswego number still appears in scheduling materials for insurance questions, while [the practice](https://distinctivedental.com/contact/) now promotes a different appointment line. No calls, messages, test bookings, site visits or claims checks were made. The street check accepts equivalent names for the same building, including local variations in directions or suffixes. A missing unit can still pass. Competing units for the same office require resolution or a flag. The audit did not verify pin accuracy or every suite entrance.

Practice or health-system evidence contributed to 311 checks, including 307 passes. These may also cite corroborating records. The other 89 checks relied on records, including 85 passes. Direct public evidence for all five fields is weaker in that group. A listed general dentist at an open facility or current plan location can support scope and operation indirectly. A specialty-focused practice, unclear current intake or conflicting locator calls for caution. The same older provider entries can circulate across directories. A state equipment listing alone cannot establish care. The builder, reviewer and sources overlap and current pages can change.

## The eight exceptions

| ID | Issue at the time of the draw |
| --- | --- |
| `iema-9253613` | Lincoln Park Dentistry was the facility name. [SoBelle](https://www.sobellefamilydentistry.com/contact) now identifies the office at that suite and number. Counted as an outdated public name. |
| `iema-9209719` | Edidin at Old Orchard. Suite 300 in state and business records versus 3 in plan data. |
| `ext-1b16907f1e6d55ee` | Belke in the Loop. Conflicting practice profiles use suites 2610 and 605. |
| `ext-dbca12e104bdc001` | American Dental on Kedzie. Directories show the contact. The operator's current patient pages leave the line and current operation unclear. |
| `ext-b6135593aed621d9` | A general practice is supported on Madison in Unit 12, but its current dentist may differ from the sampled name. |
| `iema-9199761` | Dr. Grabavoy in Shorewood advertises TMJ and facial pain treatment. His credentials do not resolve current routine intake. |
| `iema-9056987` | The Arlington Heights practice gives the fourth floor. Other sources give 400 and 450. |
| `lead-5e48213d729c7949` | Back of the Yards appears on the Spanish MetroSmiles site. The appointment selector omits it. Current operation remains uncertain. |

## Reproduce

From the tracker checkout, run the following command.

```sh
./directory/run score --run directory/quality/2026-12-20-followup/audit
```

The public files reproduce the rubric, complete membership, field counts and score. The local run also verifies the original draw from the private, immutable edition and sample. It contains the original displayed contacts, including subsequently revised entries. Changes after selection belong to subsequent publications. See the [separate plan comparison](../shared-benchmark.json) for coverage overlap. Neither exercise supplies the number of practices in Chicagoland.
