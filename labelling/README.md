# Second-labeller sheets (about 45 minutes)

**Done (2026-12-10).** The sheets hold my answers, and `agreement.md` has the scores
(also in `results/summary.md`, "Agreement with a second labeller").

Every "found" and "known rejection" number in the evaluation rests on labels one person
wrote: the answer key (`answer_key/gold_links.json`) and the rejection rules
(`config/rejection_rules.json`). These two sheets measure how far a second person agrees.
Label them **before** opening the answer key or `results/findings_scored.csv`, which
contain the answers.

## The easy way: the labelling page

In Terminal, from the repository folder, run:

```bash
cd ~/Downloads/takehome
```

```bash
python3 -m critique_eval.sheets label
```

A browser tab opens at `http://127.0.0.1:8765`. It shows one question at a time with the
screenshot beside it and the planted element outlined. Click an answer (or press
`S` / `P` / `N`) and it is saved straight into the sheet, then the next question appears.
Sheet 2 is the second tab. You can stop and come back at any time: it reopens at your first
unanswered question. The page runs only on your computer and never reads the answer key.
When everything is answered, press Ctrl+C in Terminal and run:

```bash
python3 -m critique_eval.sheets score
```

## Or: edit the CSVs directly

Open each screenshot from the `screenshot` column (for example `screens/s05.png`) when the
text alone doesn't settle it. Write your answer in the `your_…` column; `your_note` is
optional. Edit the sheets in any spreadsheet app or text editor and save them as CSV under the same
names; Excel's or Numbers' CSV formats (with or without UTF-8, comma or semicolon) all
work. Keep the `item`, `planted_id` and `finding_id` columns. Answers may be abbreviated:
`s` / `p` / `n` for links, and `kr-02`, `kr2`, `2` or `none` for rules. A row you leave blank
is reported as blank, not counted.

This prints the agreement and writes `labelling/agreement.md`. The next
`python3 -m critique_eval` run includes it in `results/summary.md`.

## 1. `links_sheet.csv`: does this finding address this planted problem? (50 rows, ~30 min)

Each row pairs one planted problem with one critic finding from the same screen. Answer
`strong`, `partial` or `none` (or `s` / `p` / `n`):

- **strong**: the finding names the planted element (or an obviously equivalent label,
  such as "the middle card" for the "Edge everywhere" card) **and** describes its defect,
  in any wording ("sits 26px lower" is the same defect as "extra gap above").
- **partial**: it describes the defect but on the neighbouring element ("the row above
  is too tall" for "extra gap above this row"), or without saying which element ("the
  cards' tops differ").
- **none**: anything else, including the right element with a different complaint, and
  a finding that only quotes the element's text while complaining about something else.

## 2. `rejections_sheet.csv`: does a known rejection apply? (30 rows, ~15 min)

The designer listed things they never want flagged (full wording in
`labels/known_rejections.json`). For each finding, answer the rule that applies
(`kr-01` … `kr-14`) or `none`. A rule applies when the finding complains about the thing
the designer said is fine, not merely when it mentions that element.

| Rule | The designer said this is fine |
|---|---|
| kr-01 | the hamburger menu icon (no label needed, not unclear) |
| kr-02 | overflow menus, ⋮ or ⋯ (two on one screen is fine too) |
| kr-03 | the share icon (box with an arrow) |
| kr-04 | heart / save icons (no label needed) |
| kr-05 | a cart icon in the header (no label needed) |
| kr-06 | carousel / pagination dots (not too small, pale or unclear) |
| kr-07 | text-formatting toolbar icons: bold, italic, link, list, image (no labels, not too small) |
| kr-08 | collaborator avatars in an editor header (no explanation needed) |
| kr-09 | the bottom tab bar (inactive tabs not too low in contrast, icons not unclear) |
| kr-10 | pale bars on the revenue chart, screen s01 only (on purpose) |
| kr-11 | flat colour blocks standing in for photos (placeholders, ignore) |
| kr-12 | empty space at the bottom of a page or above pinned footer buttons |
| kr-13 | small uppercase table headers (house style, not a hierarchy or contrast problem) |
| kr-14 | a magnifying-glass icon in a search field |

## After you finish: how the rows were chosen

(Read this only after labelling: knowing the mix of answers can bias your calls.)

`python3 -m critique_eval.sheets make` (seeded, so it is reproducible) picked:

- **Links**: 20 pairs the answer key calls strong, 10 it calls partial, and 20 hard
  negatives: same screen, and either the keyword matcher links them or the finding names
  the planted element. Shuffled.
- **Rejections**: 15 findings a rejection rule caught, and 15 'other' findings that mention
  the kinds of elements the rules cover (icons, avatars, tabs, dots, empty space, headers…).
  Shuffled.

`make` will not overwrite a sheet that already has answers in it.
