# Review a daily job briefing locally

Open a generated HTML review in a browser. Choose **Paste briefing**, paste the dated report and select **Review changes**. Search a practice, compare its advertised terms with dated sources, use the job status and follow-up fields, then choose **Save history** before closing the file. Use **Open history** in a fresh copy to bring back the reports and your own decisions. Opening a history file replaces the current view. It does not update the website.

A review embeds a public directory snapshot. It runs without an internet connection. Links to a live office card or source open only when clicked. The controls make no server requests. The HTML can contain private notes from its initial import. The JSON download includes extracted content and your edits in plain text. Keep both files private. The filter for personal material is best effort. Paste only the briefing when possible. Follow-up rows require opting in.

## Generate a new copy

From the tracker repository, run one of these commands. The first gives you a fresh file ready for pasting. The second uses a private report you already have.

```sh
./directory/run briefing
./directory/run briefing --run data/office_directory/2026-12-20 --file ~/Downloads/today.md --draft ~/Downloads/dental-review.html
```

Default output goes under the selected run’s ignored `briefings/` folder. Use a fresh filename to avoid overwriting a copy. To refresh evidence, save the JSON history, generate a review from the newer edition and open that history. Seeding from a text file uses Node 20 or newer. The unseeded export only needs the Python environment used by the directory.

## How to interpret it

- The headline total comes from the report. A card requires an individual job description in the changes or featured section. The searchable index preserves grouped lines separately. One line can refer to multiple jobs.
- A street, phone or suite can identify an office together with the name. A group affiliation needs address evidence. Conflicting units and multiple candidates prevent automatic selection. Name plus city alone produces a possible match. A personal office choice is bound to the office ID, name, address, city and ZIP.
- Repeating the same briefing leaves the history intact. Different requisitions stay separate. Repeated cards without identifiers can only be linked provisionally by employer, place or office evidence. Review the history when a practice runs similar ads. An earlier card stays available when a later briefing omits it.
- New graduate eligibility, recruiting for a particular class and an employer-confirmed start are separate. The tracker preserves advertised terms and suggests questions. An expired listing or board age warning prompts a check. Only you change your application status.
- The importer reads plain text or Markdown with dated headings and recognizable sections. If clipboard text omitted links, use the live practice evidence or paste Markdown with HTTPS links. It does not sign into another service, scan in the background, send messages, or reconstruct unobserved jobs. A list of filenames in a chat does not supply the files.

## Browser adapter

`index.mjs` is dependency-free. Import it directly or vendor it with its tests. Provide the rows from the public directory response or the local edition. The standalone review adds no production fields. Pass a previous state only from a private review.

```js
import { parseBriefing, compareBriefings } from './index.mjs'
const parsed = parseBriefing(plainText, { includeFollowUps: false })
const review = compareBriefings(parsed, directory.visible, previousState)
```

Use the warnings to surface missing sections, coverage limits and ambiguous comparisons. Treat the text as untrusted. Display it with text nodes. Keep the report, history, applicant choices and search terms off shared endpoints and out of analytics. Synthetic fixtures and tests are in `index.test.mjs`. Run `node --test directory/briefing/index.test.mjs` from the repository root.
