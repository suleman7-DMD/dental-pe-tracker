# ZIP coverage study

Compare the frozen [December 20 edition](../entrances-readback.json) to a separately assembled list of patient offices. The [protocol](protocol.json) specifies the draw, edition and searches. The test concerns omissions. The [400-contact audit](../audit/README.md) concerns support for listings already in the directory.

## Before matching

Use all 269 watched ZIPs as the frame. Take the first 24 under the seeded ordering. Use the stored postal label in search terms, including when other cities also use that ZIP. Keep zeroes, unique addresses and post office ZIPs. Keep the six optional nearby ZIPs outside the frame.

Run the same nine searches for each ZIP. Preserve results in rank order privately, up to 15 per search. Exclude the held-out network. Search in English and Spanish and look separately for new offices. Search results and provider lists can give leads. A plan entry or a registered dentist alone cannot put an office in the reference set.

Build the reference from public patient-facing evidence, without using directory names, phone numbers or addresses to generate the initial searches. For the primary comparison require a location in the sampled ZIP, patient contact, current practice identity and affirmative evidence of routine adult general care. Include mixed practices where that care can be tied to the location. Keep optional leads, specialty exclusions, possible duplicates, out-of-area results and uncertain branches separate. Deduplicate by the patient practice at the physical site. Count multiple clinicians and appointment lines once. Keep distinct tenants separate when supported. Freeze the external reference before joining to the saved edition.

## After matching

Show the strict address and phone comparison separately from adjudicated matches. Review alternate numbers, suite disagreements, building neighbors, aliases and moves. A phone change alone should not count as an omitted practice. Use a separate category for unresolved cases. Check the reverse direction as well. Failure to surface in these searches does not establish an incorrect directory entry.

Report results for this observed set. ZIPs have different numbers of offices and public websites vary in visibility. The sample has geographic clustering, coverage bias, possible source overlap and a single reviewer who has already worked on this market. It is not an independent audit by a second reviewer. No estimate of the total number of practices, market recall, current network participation or contact accuracy follows from these counts.
