# Anki Card Maker

Turns lecture notes (PDF, PPTX, DOCX, TXT) into topic-sorted Anki cards using **any
OpenAI-compatible AI API**. It runs on your computer and needs no Claude subscription.

Per topic you get a few **dense concept cards** (answer, key points, flow chips, summary table, treatment,
best test to confirm and exclude, worked calculation, "beyond the slides" box, algorithm diagram, exam tip,
hidden slide drop-down), each with a **reverse card** (the clues shown, you name the concept), plus grouped
fill-in-the-blank cards, a few type-in and two-way cards. Few cards, each comprehensive, by design.

## One-time setup
1. `pip install -r requirements.txt`
2. Install **Anki** + the **AnkiConnect** add-on (code `2055492159`). Keep Anki open while generating.
3. Get a key (NVIDIA is free at https://build.nvidia.com -> *Get API Key*).

## Use the window (easiest)
Double-click **`CardMaker.pyw`**.
1. *Browse* to your notes file (PDF / PPTX / DOCX / TXT).
2. Type the deck, e.g. `Year 4::Semester 1::Internal Medicine`.
3. First time only: paste your API key and press *Save key* (stored in `.env` on this computer).
4. Press **Generate cards**. The AI splits the file into topics; each becomes a subdeck.

Tick *Preview only* the first time you try a new file: it saves `<file>.cards.json` to read and sends nothing to Anki.

## Command line (same engine)
`python cardmaker.py make "notes.pdf" --deck "Year 4::Semester 1::Medicine" --diagrams`

| Option | Meaning |
|---|---|
| `--dry-run` | Preview only |
| `--diagrams` | PDF only: also make image-labelling cards |
| `--max-chunks 2` | Cheap test (only 2 AI calls) |
| `--apkg out.apkg` | Write an importable file instead of using Anki |
| `--provider openai|groq|gemini|openrouter` | Other AI provider (key in `.env`) |
| `--model NAME` | Pick the model; `python cardmaker.py models` lists what your provider offers |

You can also drag a file onto `make-cards.bat`.

## Good to know
* Re-running the same file is free and safe: AI answers are cached in `.cache/` and Anki skips duplicates.
* AI can make mistakes (especially doses and numbers). Skim new cards before trusting them.
* Providers retire models: if you see "model ... is no longer available", run `python cardmaker.py models`
  and set the model in the window (or `CARDMAKER_MODEL=` in `.env`).
* Scanned PDFs (pictures of pages) contain no text; run OCR first.
* Diagram cards work for PDFs only (labels are located on the real page and checked before use).
* Tests: `python -m unittest discover -s tests`
* The key lives only in `.env` (git-ignored). Never paste it into chat or commit it.


## Download the ready-made app (Windows)
See the [Releases](../../releases/latest) page or the download page of this repository. No Python needed.
