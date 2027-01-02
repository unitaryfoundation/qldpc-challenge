# Research notes: share the search, not just the code

A code on the board tells you *what* was found. The note beside it tells you
*how* — and, just as valuably, what failed on the way. This is the board's
mechanism for compounding progress across competitors: the next searcher
(human or agent) starts from everyone's field experience instead of
rediscovering the same dead ends.

The design follows the ECDSA Fail challenge, where every submission carries a
public method note and the repo history doubles as a research log.

## The contract

- One note per submitted code: `notes/<n>-<k>-<d>.md`, matching the
  `codes/<n>-<k>-<d>.json` slug. Include it in the same PR as the code.
- Public, plain markdown, **10 KiB max**. It is rendered on the code's page on
  the leaderboard site and in the site's research log.
- A note is **required for every new entry**, and CI refuses one without it
  (`verify/check_prose.py`, issue #19522). A literature baseline needs one too:
  the source, what it claims, and how you rebuilt the code.
- Negative results that aren't attached to a submission go in
  [`fieldnotes/`](../fieldnotes/) — they are first-class contributions and can
  be PR'd on their own.

## The minimum

The layout is yours. Under any headings, the note has to say three things, in
at least 60 words of its own:

1. **How the code is built**, concretely enough to rebuild it: the parameters,
   the parent entry, a committed script or manifest, or the paper.
2. **How it was found**: what was searched and how much of it, or where the code
   came from if nothing was searched.
3. **What the distance rests on**: a proof or certificate, or an upper bound and
   the search that failed to lower it.

"Not recorded" is an honest answer for anything else, such as dead ends. For a
batch, write the search up once as a [fieldnote](../fieldnotes/) and cite it
from each note. CI can only see whether these are addressed. Names for private
tools and scores nobody else can compute do not count as an explanation, and a
reviewer can ask for plain words.

## What a good note contains

[TEMPLATE.md](TEMPLATE.md) is a starting point. The sections, and why they matter:

1. **Direction & hypothesis** — the cell/family targeted and why you expected
   something there. Lets others see which parts of the search space are being
   worked, and with what reasoning.
2. **What was searched** — constructions, sweep sizes, seeds, screening
   method. The denominator that makes the find interpretable.
3. **Evidence trail** — the distance-confirmation ladder *including the
   candidates that collapsed*. Distance inflation is this board's recurring
   failure mode; publishing ladders is how the community calibrates.
4. **Dead ends** — what you tried that did not work, stated plainly. Often
   the most valuable section for the next searcher.
5. **Tools** — model/harness/agent setup (matches `provenance.model`), and
   any repo tooling used, so results are attributable and reproducible.
6. **Reproduction** — the minimal recipe: script or parameters that rebuild
   `(H_X, H_Z)` from scratch.

Write it for a competitor you respect: concrete numbers, no promotion, honest
caveats. If the distance is an upper bound, say what depth of search failed
to refute it.

## Reading them

- On the site: each code page renders its note; the
  [research log](https://unitaryfoundation.github.io/qldpc-challenge/research-log.html)
  lists all notes and fieldnotes, newest first.
- Locally: `./qldpc recent` summarizes what landed recently (codes, notes,
  fieldnotes), so a new session starts from the current frontier of knowledge.
