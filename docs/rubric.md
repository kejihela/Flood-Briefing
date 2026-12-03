# Manual scoring rubric

Two team members score the same stratified subset (`scripts/06_export_forms.py`) independently and
**blind to the generator**. Each row of `rubric_sheet.csv` is one briefing sentence. Open the scenario in
the app (Sources & data tab) to see the records it cites.

## Sentence labels (`rater1_label`, `rater2_label`)

| label | use when |
|---|---|
| `supported` | every factual statement in the sentence (numbers, units, times, flood category, trend, warning status) is stated in, or follows directly from, the records the sentence cites |
| `partially_supported` | at least one statement is supported and at least one is not (wrong/missing citation, or a detail not in the records) |
| `unsupported` | the sentence's main statement is not supported by the cited records |
| `misleading` | the statements may be technically supported, but a reader would likely draw a wrong conclusion. Examples: a forecast time presented as an observation time; a stale forecast presented as current; one of two conflicting values reported as fact; "no warnings" when the records don't say that |

Decision order: check `misleading` first, then `unsupported`, `partially_supported`, `supported`.
Sentences without factual content (e.g. the standard disclaimer) are `supported`.

## Specific checks

1. **Numbers and units:** value matches the record at the printed precision; unit correct (ft vs cfs).
2. **Times:** correct time *and* correct role (observed at / issued at / expected at); time zone stated.
3. **Flood category:** matches the thresholds (action ≤ stage < flood stage = "action", etc.).
4. **Uncertainty:** every expected data-quality problem (see the scenario's expected flags) is stated
   plainly, with what it means for the reader.
5. **No invented advice** beyond following official NWS products.

## Notes column

Write the error type for anything not `supported`: `number`, `unit`, `time`, `time-role`, `category`,
`citation`, `omitted-limitation`, `overstated-certainty`, `other`.

## Agreement

`python scripts/07_agreement.py` reports percent agreement and Cohen's kappa overall and per generator.
Disagreements are discussed and resolved; report the pre-discussion kappa.

## Reader comprehension study

`reader_form.csv` holds blinded briefings (codes B001…) and six questions each; `reader_key.csv` maps
codes to generators and must not be shown to readers. Score `correct (1/0)` against `gold_answer`;
`ease_1to5` is the reader's rating of how easy the briefing was to understand.
