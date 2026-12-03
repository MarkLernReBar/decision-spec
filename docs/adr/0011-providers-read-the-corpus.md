# ADR 0011: Providers read the corpus, not a budget-limited selection

Status: accepted.

## Context

The measurement providers — extraction and counting — were handed the same
budget-limited evidence selection the judging stage uses. That selection is built
to bound the state a judge sees: a few passages per facet. It was the wrong input
for candidate generation, and the failure was not obvious.

Widening the crawl appeared to *lose* values instead of gaining them: more pages
changed which chunks the judge's selection happened to pick, and the chunk
carrying a stated total stopped being among them. Every listing key appeared to
come from one page however many pages were crawled.

With the providers read from the full account corpus, two claims were corrected:

- **A count from a partial crawl was not the problem.** A listing engine renders
  its inventory on one page, so the count was never truncated by crawl depth. The
  provider's view of the corpus was what was incomplete.
- **A band derived from a count is not an independent cross-check.** Comparing a
  prose guess at a size to a reproducible count of the same size measures the
  guess's error rate, not the count's. When they disagreed, the count was right.

## Decision

- **Candidate generation and enumeration read the whole corpus for the record**,
  not the judge's selection. Candidate generation is a regex and the state carries
  only the candidates, so there was never a token-budget reason to restrict it.
  This makes the candidate set **monotone in what was crawled**: a wider crawl can
  add candidates and can never remove one.
- **The generate-and-verify measurement lane stays on the selection**, because its
  prompt is the passages themselves and is bounded differently.
- **A derived band reads the tier names**, so the mapping from a count to a band
  is declared in the spec rather than invented. The row records which origin
  produced it.

## Consequences

- Widening the crawl can now help, which it could not before.
- A count is complete where the inventory renders on one page; the thing that was
  incomplete was the provider's view, and that claim supersedes any earlier
  statement that an enumerated count is only a floor.
- A value now has two possible origins (derived from a count, or read by a
  judge), and the row says which, so a stored value traces to its source.

## Alternatives considered

- **Keep the providers on the judging selection and widen that selection.**
  Rejected: the selection exists to bound a state full of passages; candidates are
  short, so the bound that protects judging was silently throttling measurement.
- **Keep the cross-check for enumerated counts.** Rejected: it compared a
  reproducible count to a guess about the same page and blamed the wrong side.
