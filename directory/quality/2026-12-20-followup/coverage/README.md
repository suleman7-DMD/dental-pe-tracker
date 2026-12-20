# ZIP coverage study

Compare the frozen [December 20 edition](../entrances-readback.json) to a separately assembled list of patient offices. The [protocol](protocol.json) specifies the draw, edition and searches. The test concerns omissions. The [400-contact audit](../audit/README.md) concerns support for listings already in the directory.

## Before matching

Use all 269 watched ZIPs as the frame. Take the first 24 under the seeded ordering. Use the stored postal label in search terms, including when other cities also use that ZIP. Keep zeroes, unique addresses and post office ZIPs. Keep the six optional nearby ZIPs outside the frame.

Run the same nine searches for each ZIP. Preserve results in rank order privately, up to 15 per search. Exclude the held-out network. Search in English and Spanish and look separately for new offices. Search results and provider lists can give leads. A plan entry or a registered dentist alone cannot put an office in the reference set.

Build the reference from public patient-facing evidence, without using directory names, phone numbers or addresses to generate the initial searches. For the primary comparison require a location in the sampled ZIP, patient contact, current practice identity and affirmative evidence of routine adult general care. Include mixed practices where that care can be tied to the location. Keep optional leads, specialty exclusions, possible duplicates, out-of-area results and uncertain branches separate. Deduplicate by the patient practice at the physical site. Count multiple clinicians and appointment lines once. Keep distinct tenants separate when supported. Freeze the external reference before joining to the saved edition.

## After matching

Show the strict address and phone comparison separately from adjudicated matches. Review alternate numbers, suite disagreements, building neighbors, aliases and moves. A phone change alone should not count as an omitted practice. Use a separate category for unresolved cases. Check the reverse direction as well. Failure to surface in these searches does not establish an incorrect directory entry.

Report results for this observed set. ZIPs have different numbers of offices and public websites vary in visibility. The sample has geographic clustering, coverage bias, possible source overlap and a single reviewer who has already worked on this market. It is not an independent audit by a second reviewer. No estimate of the total number of practices, market recall, current network participation or contact accuracy follows from these counts.

## Frozen reference · December 20

The 216 initial searches yielded 410 distinct building prompts from Illinois address text. These can include irrelevant sites, partial addresses, duplicate buildings under different spellings and false positives. I searched again by location for all 410. For 230 prompts without a first-pass match to the external leads I repeated the search with a practice or clinician hint when one was available. I used additional direct page and name checks to resolve specific cases. The numbers count searches and review prompts, not practices. Website discovery favored accessible sites with printed phone numbers and addresses.

The [reference](reference.jsonl) includes 220 patient locations, with 204 supported by practice pages and 16 using indexed practice material. Some reviews also use a corroborating third party for a ZIP or contact discrepancy. The [120 exclusion decisions](exclusions.jsonl) record reviews of domains or contacts that did not yield an additional office. A single organization may supply multiple branches. The exclusions are selective and are not a list of all search results. The [manifest](manifest.json) fingerprints the precommitted protocol and the complete reference before matching. Raw page and search text stay private.
