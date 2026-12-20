# December 20 follow-up

Times and journal dates use UTC. Counts use the 269 watched ZIPs unless marked otherwise. The six optional nearby ZIPs stay separate. The two JSON Lines files here freeze the **first pass** on the contacts and ZIPs flagged at handoff. Later dated decisions can supersede them.

## First publication

From `d3ac15b539fb1a14492548a8db965b975e65deafc0d884398d4436a26746541d` to `da8755be8c43a159d545e726fbd55b5e1c93834b2b3c2df2d10c69a7b959e089`.

- 3,169 watched locations, 240 represented ZIPs, 2,444 websites. All had a phone and map point. 62 additional nearby sites. No removals. The two additions document regular preventive care alongside prosthodontics. See [Sharifi](https://www.drsharifi.com/patient-information/first-visit/) and [Oak Park Prosthodontics in Elmwood Park](https://oakparkimplants.com/meet-team/).
- Nine existing contacts changed across both scopes. Four gained a suite. A booking phone changed in Berwyn. Three High Point links now go to individual offices. The South Elgin Becker listing gained a patient website and a practice name.
- [26 reviewed cautions](contacts.jsonl). Four cleared, ten revised, twelve retained. [29 unrepresented ZIPs](empty-zips.jsonl). Fourteen carry a USPS PO box or unique classification. Searches in the other fifteen left open questions, including a Stone Park space advertised for lease while directories still show a dentist. No branch was added on those searches alone. Absence of corroboration does not prove absence of a practice.
- The first pass added 38 journal decisions and 54 note events including four withdrawals. The old evidence audit remains frozen. The [held-out plan](first-benchmark.json) matched 914 of 1,182 contacts by address and phone, down two. Building matches stayed at 1,084. No individual misses were used for research. These figures measure overlap with one plan. They cannot supply a market denominator or an accuracy estimate.
- 100 offline tests passed. Both Supabase reads matched the edition. Both website response scopes returned the expected contacts, source dates, map points and notes. Checked search results and the new Elmwood Park office detail on desktop and mobile. No phone calls or appointment requests were made.

## Clinic publication

From `da8755be…` to `59ebfbf984fd38ea3b06bba310349c5803b3a0dfa97b19b9f88acf8cfcd30a30`.

- One addition, six changed contacts and no exits. [East Side](https://search.211illinois.org/search/a1212f0a-60a8-57e9-a6f4-cd42b119e104) shares a main number with South Chicago. The two clinic pages identify different sites. Kept prompts to confirm dental intake at East Side and Chicago Lawn because branch service descriptions remain incomplete. [PCC](https://www.pccwellness.org/our-services/dental/) has a dedicated dental number for Berwyn. [AHS Niles](https://ahsfhc.org/niles/) uses central scheduling. Dropped clinician leads tied to the prior phone matches. The automated PCC South resources also dropped when the phone changed. [PCC careers](https://www.pccwellness.org/careers/) remains a practice-level lead.
- Nine decisions and 145 observations across both scopes. [42 reviewed sites](center-proof.json) with active HRSA identifiers and community dental service evidence. The federal search returned 278 service-site records and 72 records matching a directory building. The unit of the last number is a federal record with one or more occupants in our directory. The raw list includes nondental centers, same-address programs, outside operators and restricted sites. IWS Logan Square has both a grant and a look-alike record. Counted once under the grant record. The Midwest Refuah dental site has a look-alike identifier. The status describes a program location. It cannot determine a job's eligibility for loan repayment or a particular claim's reimbursement.
- [Website check](clinic-readback.json) against 3,170 watched and 62 additional offices. Verified East Side on desktop and mobile. Held-out overlap was 916/1,182 contacts and 1,084/1,182 buildings. The 400-record draw was frozen on the preceding publication to protect its original field values. These corrections do not alter the draw.
