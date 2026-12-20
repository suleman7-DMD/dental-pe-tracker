# Chicagoland Dental · operator guide

[Directory](https://dental-pe-nextjs.vercel.app/) · [Map](https://dental-pe-nextjs.vercel.app/map) · [ZIP comparisons](https://dental-pe-nextjs.vercel.app/zips) · [Research handoff](HANDOFF.md) · [Frontend](https://github.com/suleman7-DMD/dental-pe-nextjs)

**Start with one patient-facing location that offers routine general dental care to adults.** Count a multi-dentist practice once at each physical office. Distinct practices can share a building. The original Illinois watchlist covers 269 ZIP codes. Kenilworth 60043, Hoffman Estates 60169 and 60192, South Elgin 60177, Crete 60417 and Darien 60561 are six optional additions. Keep the two geographic scopes separate when comparing editions.

The [December release report](quality/2026-12-20/release.json) gives counts at publication. Use `status` and the [live API](https://dental-pe-nextjs.vercel.app/api/directory-live) for the current edition. [HANDOFF.md](HANDOFF.md) explains the remaining gaps and which approaches have worked. The old national PE tracker, its census and its refresh scripts have different units and use different tables.

## Resume without downloading anything

Run commands from the root of this repository. The launcher uses a private virtual environment under `data/office_directory` and installs [pinned dependencies](requirements.txt) on first use. Use Python 3.11+ on macOS or Linux. A clean clone supports tests and rescoring the included public audit decisions. A prepared source folder is required for the other offline commands.

~~~sh
./directory/run test
./directory/run score --run directory/quality/2026-12-20
RUN=data/office_directory/2026-12-20
./directory/run status
./directory/run check --run "$RUN"
./directory/run handoff --run "$RUN"
./directory/run next --run "$RUN" --bucket evidence --limit 5
~~~

- `status` reads the published snapshot. `check` validates the hash, schema, client permissions, visibility and public read-back. With `--run` it also checks that the local edition matches. A local preview can legitimately differ.
- If a database lock blocks verification, the verifier retries the entire private read once in a new read-only transaction. It never retries activation. If a check fails after activation, use `status` and `check` to establish what went live before considering another publish.
- `handoff` verifies the local manifest and packet hashes and writes private CSVs to `$RUN/handoff/<edition>/`. It does no research and makes no changes to production. The files are generated outputs. Keep new work in separate drafts.
- `locations.csv` begins with explicit questions to confirm, then machine-detected location or identity issues, neighboring offices and estimated pins. Read the existing explanation first. A repeated flag can already have a good answer.
- `dossiers.csv` includes each office, pending topics, stale facts, available references and missing notes in four categories. A blank means there is no current attached note for that topic. Check team links, listings and other evidence separately.
- `patterns.csv` groups office IDs by an observed tag and scope, a plan document, or a repeated web host. Its plan references are raw matches before the app's policy filters. Use the individual source and date. Several practices may use one host without sharing an owner.
- `registration-history.csv` flags stable office IDs derived from a state number when the current matched facility differs or is absent. `registered_*` describes that original number in the run export. `matched_facility` describes current evidence. `matched_ids` lists any offices currently matched to the original number. Check the two contacts, units and dates. `matches` compares phone and compatible address independently. A missing direction can be reconciled only with a phone match. A missing unit may be compatible but cannot set `same_unit`. A changed branch page, move, new owner, old line or co-tenant may explain a flag. Never generate a facility citation from a stable office ID.
- The history report also joins dated [comparison notes](quality/2026-12-20-followup/contact-history.jsonl). It keeps every flag. `review_state` marks an unreviewed contact, an unresolved question, a reviewed contact or a changed comparison. Revisit changed rows even when a prior assessment is visible. `evidenceKey` compares the office contact including branch URL, the registration’s address, number, status and active equipment count, and the facility matches. Re-fetching an unchanged registration preserves the review date. An old review may still need fresh research. For later checks, preserve earlier records and append a dated snapshot in `directory/quality/<study>/contact-history.jsonl` using `handoff.evidence_key` on the comparison row before CSV conversion. The latest check through the edition date wins, with later entries breaking ties. The join affects only the private report.
- `next`, `build`, `enrich`, `map`, `apply`, `handoff`, `registry`, `equipment`, `permits`, `centers`, `website`, `sample`, `score` and `benchmark` default to the most recent dated folder with an edition. An explicit `--run` makes replay unambiguous.

`./directory/run registry --run "$RUN"` checks the local [CMS publication](https://download.cms.gov/nppes/NPI_Files.html) for private research lists under `$RUN/registry/`. The contact and NPI files keep business phones, fax numbers and branch locations separate. Reviewers can replay a pre-fax run with `--file path/to/re-extract/nppes.jsonl` from the same release and ZIPs. The checker rejects any difference in the original rows. Neither command changes the published directory.

- `fax.csv` highlights numbers labeled as a fax on at least one different-phone record at the same building. `also_phone` indicates a local provider lists it as a voice number too. Check patient booking pages and distinct suites before changing a record.
- `recent.csv` lists local sites of active dental organizations enumerated in the 365 days ending on the edition date. Compare phone and building matches independently. An enumeration can signal a new registration, transition, old branch, mailing address or specialist. It cannot date an opening, identify the practice owner or prove a patient location.
- `address-flags.csv` pairs recent registrations with office IDs at the same ZIP and house number when a street prefix is omitted or differs, only the street type differs, or a room needs review. It keeps North in North Avenue as a street name. A known matching room suppresses unrelated room differences unless the number is shared. A missing suite alone creates no flag. Counts in `overview.json` refer to pairs, so a single registration can yield several rows. Review appointment contacts and directions manually. The flags never change the strict overlap counts, public addresses or pins.

### Chicago construction and sign permits

Run `./directory/run equipment --run "$RUN"` to collect public Illinois dental X-ray counts under `equipment/` in the private run. Add `--offline` to replay that cache. Online collection resumes by registration ID within a run. Start a fresh run to recheck dates. Neither command updates the directory. Keep raw pages, model numbers, serials and room names out of the repository.

Inspect `review.jsonl` and independently check candidates in `proposed.jsonl` against the [active registration](https://public.iema.state.il.us/RadHealthFacilitySearch/) and the patient contact. Copy only approved records to [equipment.jsonl](equipment.jsonl), one per office and registration. Build and inspect the diff. Every build rechecks identity, exact phone, building and unit, date within 120 days of the edition, conflicting uses and the registration fingerprint. A manual technology note, contact caution, permit or prior withdrawal takes precedence. The published `technology` observation carries only the `equipment` tag and the registration link. Multiple devices can share a room and mobile devices can move. A registration alone establishes neither patient volume, operatories, current staffing nor ownership.

Run `./directory/run permits --run "$RUN"` to pull selected fields from [Chicago building permits](https://data.cityofchicago.org/Buildings/Building-Permits/ydr8-5enu). Use `--offline` to replay the saved response. Each online run replaces this private cache. The search spans January 1 three years before the edition year through the edition date. It screens work descriptions for dental, dentist, orthodontic, oral surgery, endodontic and periodontal terms. The city's statuses and milestones reflect the download date, even on a historical run. Missing statuses are common for signs.

The `permits/` folder includes `all.csv` with each matching project and `addresses.csv` with the latest permit per parsed address. The order favors unmatched addresses, then recent organization registrations. Run `registry` on the same edition first for the optional NPI column. A blank NPI column is inconclusive if `overview.json` has a null registry digest. The comparison checks Chicago addresses only, without a ZIP in the permit file. Inspect all older permits using the `latest` number. Work descriptions can give another entrance or unit.

Check the tenant, contact, services and opening status directly. A permit might refer to an old occupant, a proposed office, a specialist, an institutional project or part of a shared building. A plan for chairs does not establish installed capacity or patient volume. This comparison cannot estimate omissions across the market. No permit or NPI flag can edit, suppress or add an office.

## First setup and new source runs

The installed database provides the watched ZIPs, original projection, previous web checks, suite pilot and job-hunt research. This repository alone cannot recreate that history. Put `SUPABASE_POOLER_URL` in the environment or untracked root `.env`. Public read-back also needs `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY`. Never commit credentials, provider exports or source caches. The frontend is a separate app and needs only the public client settings for the directory.

A full collection needs network access, installed Google Chrome for the state export, free space for the CMS archive and DuckDB downloads, and access to the existing project. If a run stops, resume with the same folder. For a fresh snapshot use a new dated folder. The first run visits thousands of websites under per-domain limits and can take hours. Cached builds cost much less. No paid model or BU login is needed to start.

~~~sh
RUN="data/office_directory/$(date -u +%F)"
./directory/run refresh --run "$RUN" --workers 5
./directory/run handoff --run "$RUN"
~~~

`refresh` takes a read-only database snapshot, collects and matches sources, checks addresses, enriches profiles, then builds a preview. `--quick` skips the optional enrichment pass. `enrich` resumes that pass and rebuilds. `map` recalculates coordinate inputs only. Run `build` afterward. A same-folder refresh can reuse previous source dates. Check `run.json`. The CLI rejects stale or broken required inputs and incomplete website collection on publish. The 45-day input window measures retrieval age. Some underlying records can be years older.

### Optional Data Axle input

Put untouched Reference Solutions CSVs under `data/data-axle/inbox/` or pass a directory with `--axle`. No renaming, fixed column order, ZIP batching or 383-column export is needed. Include company or business name, street address, state and ZIP. City, suite, phone, website, stable business ID, updated date and business or individual type help. Keep industry codes and source IDs if available. See [accepted headers](../scrapers/office_directory/sources.py).

~~~sh
./directory/run refresh --run "$RUN" --axle /path/to/local/exports --workers 5
~~~

`import --axle /path/to/local/exports` stages CSVs only. In a new empty folder it needs the original SQLite ZIP table. A refreshed folder already has ZIPs. To omit a staged import, start a new run with the inbox empty and no `--axle` argument. Commercial rows help find leads. They do not establish current operation or closure. The December run reused 184 files, collapsed 36,083 repeats and kept 10,560 distinct source records across 245 ZIPs. Those counts describe the input.

## Review offices in batches

~~~sh
./directory/run next --run "$RUN" --zip 60428 --limit 5
./directory/run next --run "$RUN" --recheck possible_move --limit 5
./directory/run next --run "$RUN" --discover --limit 5
./directory/run next --run "$RUN" --bucket evidence --limit 5 --draft "$RUN/sites-01.jsonl"
./directory/run next --run "$RUN" --id iema-9167768
~~~

Use one of `--bucket evidence|conflict|unconfirmed|overlap`, `--discover`, `--recheck all` or a specific recheck reason from `--help`. Searches by ID also work for live offices. The private packets may contain alternate numbers, possible prior addresses and search queries. Use them to find published patient contacts. Keep residential, individual contact and unverified historical details out of the journal.

In `--discover`, `shared_building` identifies a possible additional office in a mapped building. Check the room, practice name, patient phone, adult appointment options and dates. A distinct suite or independent supporting record can trigger review. An alternate marketing number, two clinicians in one suite or a specialty service may still represent just one general practice. Preserve conflicting directions and any useful second scheduling line on that office. A changed contact may reveal a second lead on the next build.

1. Prefer the branch's contact, booking and service pages. Check routine exams or preventive care, current address, suite, ZIP and phone. Consider both the site and its provider records. A directory of specialists can include a general dentist who only handles implants.
2. Compare the normalized address and phone with existing offices, nearby suites, other branches and previous removals. Check newer moves, transfers, closures or enrollment restrictions. Document disagreements. Use a dentist's published name when the brand is unclear.
3. Edit the new private JSON Lines file. Remove undecided lines. Replace `research` with `include` or `hold` and give a dated public explanation and HTTPS links. An inclusion needs name, address with confirmed suite when known, city, five-digit ZIP, phone and a cited practice website or `null`. A hold can name a different live office with `match`. A newly discovered office can use a stable `office-<slug>`. Keep `supersedes` from the draft to protect concurrent work.
4. Check the proposed batch against the full edition. A successful apply appends to [reviews.jsonl](reviews.jsonl) and rebuilds locally. An exclusion is a directory decision. It does not imply a business closed.

~~~sh
./directory/run apply --run "$RUN" --file "$RUN/sites-01.jsonl" --preview
./directory/run apply --run "$RUN" --file "$RUN/sites-01.jsonl"
./directory/run map --run "$RUN"
./directory/run build --run "$RUN"
~~~

The map step matters after new streets or suites. `build --offline` uses a complete cache without contacting the database and skips comparison to live. Keep working drafts and run folders out of Git. Check [the review validator](../scrapers/office_directory/decisions.py) and [the resolver](../scrapers/office_directory/resolve.py) for edge cases. A chain using a central phone needs branch-specific booking evidence.

### Two practices at one suite

An exact suite match normally blocks a second office. Check separate patient-facing names, phone lines, independent advertising, general care and any overlap in equipment or clinicians. Check for a sale, succession, referral, departmental line or alternate number. If they are separate practices, explain why in two dated reviews. This distinction describes scheduling and care. Legal ownership may be unknown.

- Both reviews must name the other office in `independent_neighbors` and cite **both** Illinois facility pages in `links`. For each contact the usual evidence is one active nonmobile facility with the exact suite and phone, plus a corroborating general dentist source. Separate provider listings alone cannot qualify.
- Check for portable equipment or registration in another unit. In that case, **both** offices need their own appointment website, separate dentist evidence, and a distinct primary CMS dental registration matching the entire suite and phone. Enter the matching ten-digit `suite_npi` as text for each and cite both [CMS provider pages](https://npiregistry.cms.hhs.gov/) and exactly two state facilities on both reviews. The build checks recent data snapshots (120 days), CMS record updates within 730 days, scope and license flags, and a separately registered open state contact with active equipment, phone and building for each. The Illinois records in this test only corroborate the building and telephone. The usual `npi` can differ from `suite_npi` when the exact record is for a dental clinic. Explain any conflicting suite in a patient contact caution.
- Set `suite_booking` to the cited practice website showing how to make an appointment. For a practice without a website, use a dated ad showing the name, location and appointment contact in a publication with a page anchor such as `.pdf#page=6`. At least one office needs a direct website. The reviewer reads the evidence and checks the advertising date. The program checks the links, separate domains, review dates and matching registrations.
- Review both offices together on the same date. A later edit must supply the booking evidence again. If a peer is withheld or moves to a distinct unit, the published exception ends. Each practice gets its own ID and can share a map point. Preserve any useful disambiguation as a contact note.

## Add practice notes

~~~sh
./directory/run next --run "$RUN" --notes --limit 5
./directory/run next --run "$RUN" --notes payment --limit 5 --draft "$RUN/payment-01.jsonl"
./directory/run next --run "$RUN" --notes contact --id iema-9167768
~~~

Open the original page. Check its scope. Complete the selected drafts with `scope` set to `office` or `practice`, an HTTPS `link`, supported `tags` and a short factual `text`. Preserve `bind`, the date and any `supersedes` value. Use `--id` for a topic without an automatic lead. For a withdrawal, retain only ID, kind, bind, date and supersedes, then add `"withdraw":true`. A changed identity needs fresh research before a note follows it.

~~~sh
./directory/run apply --run "$RUN" --notes payment --file "$RUN/payment-01.jsonl" --preview
./directory/run apply --run "$RUN" --notes payment --file "$RUN/payment-01.jsonl"
./directory/run build --run "$RUN"
~~~

[notes.jsonl](notes.jsonl) holds the individually reviewed observations. The [allowed topics and expiration windows](../scrapers/office_directory/notes.py) cover contact cautions, payment, affordability, team, affiliation, history, facilities, work, languages, hours, care and technology. Contact cautions are office-specific and appear beside the address. Automatic website summaries are separately marked. Short research extracts stay local. A practice statement about a plan can conflict with a directory match. The app suppresses conflicting plan entries and asks the reader to call. A team page shows the names listed on that date. Staffing can differ.

### Preserve sources after a postal change

Use [postal-history.json](postal-history.json) only for an individually reviewed change to the delivery ZIP of the same office. Keep the source evidence in [reviews.jsonl](reviews.jsonl). Record the ID, current `notes.binding`, review date, current `zip`, `previousZip`, public postal reference and reason. A year after review, after a contact change or if a different mapped office uses the former contact, the exception stops applying. The older code can recover current directory references with their original dates and menu links from an otherwise matching site. Current postal matches take precedence for the same product. These exceptions leave admission, grades, pins, team evidence and the independent benchmark unchanged. Check map positions and any loss of profile fields separately.

## Review a job briefing privately

Run `./directory/run briefing --run "$RUN"` to make a portable, offline [job review](briefing/README.md). Paste a dated report, compare it with the office evidence and save a personal history file. The importer keeps private observations and application decisions outside the published directory. No background service or internet access is required.

## Review community clinics and employer evidence

`./directory/run centers --run "$RUN"` retrieves the [HRSA active service-site layer](https://gisportal.hrsa.gov/server/rest/services/HealthCareFacilities/PrimaryHealthCareFacilities_FS/MapServer/0) for Illinois. Use `--offline` to replay a downloaded file. It writes a private `centers.csv` and a summary with verified links in `center-proof.json`. Requests exclude administrative names, emails and telephone numbers. Each record has a BPS site number. The same building can have separate medical and dental suites or more than one program record.

1. Review each branch’s address, operator, suite and adult general dentistry evidence. Start with the operator's dental program, hours or appointment page. Review adult eligibility separately. A health center can host an outside dental business, and a campus can be restricted to students.
2. Record an office-level `affiliation` observation with the dental source, the matching BPS identifier in the text, `community_clinic` and `fqhc`. Include `fqhc_look_alike` for a [designated look-alike](https://www.cms.gov/files/document/mln006397-federally-qualified-health-center.pdf#page=5). This tracks program service sites. It does not establish the billing status of an individual clinician or service. Keep unconfirmed program relationships untagged.
3. Run `centers` again on the rebuilt edition. Check that no identifier is reused or has moved, the program type agrees and the address is compatible. The command cannot decide whether an operator actually provides the dental service. It never adds an office or note.

`owner_associate` requires both roles at one office. A multi-dentist roster alone is insufficient. `dso` means documented support by a named organization. `local_brand` denotes that the supported practice uses a local public name. `national_brand` and `multi_site` describe branding and locations. No control or acquisition follows from a shared host or a branch roster. Use an office-level `dentist_role` plus `recruitment` only for a specific listing and retain the original role, location and observation date. `operatories` describes reported capacity. `workload` requires an explicit measure with units, time period and attribution. Never turn a permit or a job target into actual visits.

Use `dentist_owned_group` with `affiliation` and `multi_site` when both the office relationship and the group's own ownership statement are documented. Preserve disagreements about the support model in the observation. Local equity and clinical roles need their own evidence. Keep `dentist_owned` in the team topic for local ownership.

Read the body of every job posting. A closed role or rolling waiting list can supply a careers link. Distinguish the date checked from the date posted. A specific role can cover multiple offices. Link each, then count the ad once using its primary source ID. Prefer direct listings. The tracker accepts one exact public Indeed identifier at `https://www.indeed.com/viewjob?jk=<16 lowercase hexadecimal characters>` for evidence and history. No additional parameters, fragments, redirects or application sessions qualify. Offline previews validate the format. Before activating or rolling back an edition containing such citations, the publisher requires a successful HEAD response from the live API with `X-Directory-Job-Key: v1`. If unavailable, check the deployment first. Use a verified employer page as an alternative if it directly supports the claim. Compare every public note after activation.

### Record practice and career evidence

- Keep specific product names separate from payment mechanics. Use `delta_ppo` with `ppo`, `delta_premier` only with explicit Premier evidence, `medicare_advantage` with `medicare` and `dmo` for explicitly named DMOs. These tags require individual review. Record the precise statement about acceptance or contract status and any age or branch limit. A logo, form, insurer listing or courtesy claim does not establish a network contract. A practice can bill fee for service while participating in networks.
- Add `mentorship` with `training` only for an explicit dentist mentoring offer. Add `partnership_path` to a dentist role or careers page that describes a route to equity. Use practice scope for a group program and confirm branch availability separately. Keep continuing education, a shared roster and experience requirements distinct from mentoring.
- Use `new_grad` and `daily_minimum` only on an individually reviewed office `dentist_role` with `recruitment`. A graduate invitation may omit the class year and a daily floor may omit the amount. Preserve those gaps. Use the history topic with `recruiting_history` and optionally `grad_campaign` for an earlier invitation to a graduating class. Keep expired ad IDs distinct from newer roles at the same location.
- Work observations currently age out after 60 days, payment after 120, affiliation after 180 and history after 730. A work observation can outlast the vacancy. Check the specific ad before contact and use the separate, more frequently refreshed job feed for current listings.

### Preserve an old office link after a manual review

An include decision on an Illinois facility ID can specify `retain_legacy` with a former 16-character lowercase hex office ID. Use this only after checking the identity behind both records. Cite the exact Illinois facility page. The resolver requires a unique historical unresolved contact matching the building and phone with a compatible unit, plus one matching Illinois facility with the exact current unit and number. It rejects competing assignments and historical IDs with their own decisions. Shared booking and independent neighbor exceptions cannot be combined with this field. A new practice name requires explicit reconsideration. Verify the old URL and both public scopes after the build.

### Investigate organizational relationships privately

Use the local edition, registrations and cached public pages. The command reads the reviewed support archive and writes only `research-graph.json` in the private run. Keep graph output and candidate inputs out of version control.

~~~sh
PYTHONPATH=. data/office_directory/.venv/bin/python -m scrapers.office_directory.relationships \
  --run "$RUN" --support directory/quality/2026-12-20-followup/support.jsonl
~~~

For additional reviewed leads, pass `--observations` with a private JSON Lines file. Each row needs `id`, `bind` from `notes.binding`, `checked`, `link`, `relation` and `target`. Use only direct public professional evidence from the last 90 days. For `recruiter`, cite the practice page that actually links to the target Paylocity jobs list. For `name_on_roster`, record a name as printed. A repeated name can reflect a group roster or two different people. Verify any proposed connection separately.

A documented support edge requires an active, matching affiliation note with the same date, office binding, named supporter and archived URL. A `network_name` or `historical_affiliation` needs that evidence plus the reviewed affiliation link and name in the note. A historical link also requires an integer `year` stated in the note. The graph covers a subset of documented supporters. NPI joins require a unique full contact match and remain registry references. No owner or present employment follows from a registration.

Two reviewed peers naming the same supporter can generate a private lead for an exact recruiting tenant or uncommon wording. Conflicting reviewed supporters suppress that signal. A match on both is prioritized because either trait alone can be copied, and both may share an origin. Obtain independent corroboration before writing any observation. Use `contactChecks` to inspect conflicting structured numbers against visible appointment information. Neither the graph nor the contact prompts are read by the publisher.

### Review individual website links

If a page mixes practice information with unrelated commercial links, verify an alternate page on the same site against the street, suite and patient phone. Record the dated reason and affected paths in [withheld-pages.json](withheld-pages.json). Use the hostname without `www.` and a leading slash on each path. A slash by itself affects only the home page. The filter ignores case, trailing slashes, queries and anchors. It excludes matching pages from cached contact and profile evidence while retaining historical decisions. The publication check also catches stale manual links on offices, rosters, resources and notes.

Review contact changes and any newly missing profile evidence in the preview. Never use a page exclusion as proof of closure. Restore a path only after rechecking the content and refreshing the corresponding stored evidence. Record that recheck with the new edition.

## Compare and publish

Before publishing, inspect `changes.csv`, `coverage.csv`, `offices.csv`, `review.csv`, `provider_review.csv`, `geocode_conflicts.json` and `run.json`. The changes report focuses on contact fields, grade and geometry. The companion `profile-changes.csv` separates new, changed and lost observations by topic and flags a changed binding as `rebound`. It also catches coverage losses in roster, resource and plan records. Recheck notes that disappeared after a changed contact. Review omissions from sources that failed or returned fewer records. Keep copies of prior comparisons if needed, as another build can replace them.

~~~sh
./directory/run test
./directory/run build --run "$RUN"
./directory/run benchmark --run "$RUN"
./directory/run status
./directory/run build --run "$RUN" --publish
./directory/run check --run "$RUN"
./directory/run website --run "$RUN"
./directory/run handoff --run "$RUN"
~~~

Record the previous full revision from `status`. Publication is explicit. A [transaction](../scrapers/office_directory/store.py) validates source versions, checks the watched scope, takes a lock, verifies an immutable compressed edition and switches a single pointer in [two dedicated tables](schema.sql). Anonymous and authenticated client roles have read-only access to the current edition. The publisher can restore an archived edition with `./directory/run rollback --edition "$PREVIOUS_REVISION" --publish`. Rollback changes the active snapshot. The source journals and any newer eligible live corrections need separate review.

The `website` command checks both public response scopes against the saved edition, including individual IDs, proof, pins, note text, resources and dates. It permits flagged plan suppressions and saves counts and body sizes in `readback.json`. Investigate differences including any later web checks. Use the [live API](https://dental-pe-nextjs.vercel.app/api/directory-live) and [optional surrounding area](https://dental-pe-nextjs.vercel.app/api/directory-live?nearby=1) to compare `edition.revision`, contact fields, projected evidence, geography and counts. Open the public site at mobile and desktop widths. Verify representative corrections, a held office, a shared pin, personal note isolation, a map layer and a route. Browser clients recheck a version stamp while foregrounded. Newer eligible web checks can revise or withhold a linked office. A compatible data publication does not require redeploying the frontend.

Commit code, public decision and note journals, tests and aggregate evidence separately from the private run. Deploy the frontend from [its own repository](https://github.com/suleman7-DMD/dental-pe-nextjs). The optional [road builder](roads.py) uses an Illinois OpenStreetMap extract and a separate Python environment with NumPy, SciPy and osmium. See [routing data and license](https://github.com/suleman7-DMD/dental-pe-nextjs/tree/main/data/routing).

## Measure quality

~~~sh
./directory/run sample --run "$RUN" --size 400
./directory/run score --run "$RUN" --file "$RUN/audits/$REVISION/decisions.jsonl"
~~~

Use the full revision printed in the sample folder name as `REVISION`. The draw is deterministic from a salted hash of the edition and office ID. It includes only watched offices, hides evidence grades from the sample and freezes the edition, rubric and contact list together. Each decision needs the sampled ID, review date, evidence type, source links, a rationale, and `yes`, `no` or `unknown` for identity, address, phone, general and active. See the [December rubric](quality/2026-12-20/manifest.json) and [examples](quality/2026-12-20/decisions.jsonl). Keep every draw, including failures. Score before correcting.

Point `score --run` at a particular frozen audit to reproduce an older score. A prepared run uses only the audit matching its current edition. With a public audit directory the scorer checks the rubric, decisions and arithmetic. Replaying the draw also requires the private frozen edition and sample. The [benchmark](../scrapers/office_directory/benchmark.py) compares contact and building matches against a separate plan directory. Keep that network out of discovery and tuning while using it as a held-out reference. Neither check estimates total market coverage.

The [ZIP coverage study](quality/2026-12-20-followup/coverage/README.md) starts with an external list. Compare only against its original edition. The private folder in `FROZEN` must contain that edition's `edition.json`. The command checks hashes and the draw, validates one decision per reference and checks every directory-only row when a reverse log is present. It writes `coverage.json` next to the frozen edition. Keep later corrections separate.

~~~sh
./directory/run coverage --run "$FROZEN" --file directory/quality/2026-12-20-followup/coverage/manifest.json
~~~

### Source map

- [Illinois equipment facilities](https://public.iema.state.il.us/RadHealthFacilitySearch/), [CMS NPPES](https://download.cms.gov/nppes/NPI_Files.html) and [Illinois professional licenses](https://data.illinois.gov/Business-and-Workforce/Professional-Licensing/pzzh-kp68) provide site and practitioner signals.
- [BCBS Illinois](https://www.bcbsil.com/aca-json/il/dental_provider_il-1.json), [Dominion](https://www.dominionnational.com/Resources/dominion/providers.json), [Insure Kids Now](https://www.insurekidsnow.gov/find-a-dentist) and other dated plan documents supply separate provider listings. See [plan handling](../scrapers/office_directory/profiles.py).
- [Branch locators](locators.txt), first-party pages and [Overture Places](https://docs.overturemaps.org/guides/places/) supply leads. Consult [Overture attribution](https://docs.overturemaps.org/attribution/) before redistributing extracts. Keep raw and licensed data private.
- [County GIS](../scrapers/office_directory/county.py), National Address Database points via [Overture Addresses](https://docs.overturemaps.org/guides/addresses/), [Census geocoding](https://geocoding.geo.census.gov/geocoder/), [USPS ZIP data](../scrapers/office_directory/postal.py) and [reviewed alternatives](map-points.json) support the map. A geocode is a position estimate, even when it matches the street perfectly.
