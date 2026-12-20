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

## Results against 404d4d95

**Zero observed omissions among 220 external practices.** The [crosswalk](crosswalk.jsonl) reconciles 209 on primary phone and compatible address, three on a listed alternate number, and eight on additional review. Compatibility permits a missing unit or a narrow street variation. The [comparison](comparison.json) retains all 24 ZIPs, including two with no reference contacts.

Seven of the eight reviews resolved address formats. For example, [Molis Dental](https://molisdental.com/contact/) uses both 375 W and 16W375 for the Burr Ridge office. The eighth was a different way to reach the general practice in a shared suite. [Chicago Dental Dream Team](https://dentaldreamteam.com/Dentist-Chicago/) includes [Dr. Ferguson](https://robinfergusondds.com/) on its team and her site has a separate line. I counted one general practice at this suite. Confirm which line to use. This choice does not identify the employer or legal entity.

The [reverse check](reverse.jsonl) covered all 92 other directory contacts in these ZIPs. Only after freezing the list did I search by saved name, address and phone and review the relevant pages. The contact screen compares the street, public phone and ZIP in practice material or indexed results. For two contacts it uses separate ZIP corroboration. Of 92, 32 have direct practice pages, two have indexed practice material and 58 have only other indexed hits in this screen. A positive hit can be a historical contact or a clinician at a shared address. It does not validate all five accuracy fields. I retained competing evidence in the record. For example, [an Illinois facility record](https://public.iema.state.il.us/RadHealthFacilitySearch/Facility?facilityId=9259937) lists 2150 for Pilsen Dental Center. The [2020 sign report](https://chicityclerk.s3.amazonaws.com/s3fs-public/document_uploads/council-reports/2020/Transportation%202020-03%281%29.pdf#page=16) and [practice registry](https://npiregistry.cms.hhs.gov/provider-view/1841563475) support 2158.

| Saved website at baseline | Directory | In reference | Directory only |
| --- | ---: | ---: | ---: |
| Yes | 247 | 215 | 32 |
| No | 65 | 5 | 60 |
| All | 312 | 220 | 92 |

The strongest limitation is the low visibility of practices without a known website. The reference surfaced 87% of contacts with a saved website and 8% without one. Both collections rely on overlapping public sources. Gaps affecting the same types of office in both lists could be substantial. No extrapolation to total offices is justified. Reproduction requires the original edition and the [comparison command](../../../README.md#measure-quality).
