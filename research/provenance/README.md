# Derived provenance

Which board entries reproduce a published code, and which were found here.

The board could not answer that. The declared fields do not support it: of
1,564 rendered entries, 1,280 carry `provenance.origin: submission` and 1,074
carry no `novelty` at all, while 556 of those cite a paper in their own
construction text. `submission` records the path an entry arrived by, not
where the code came from. `arXiv:2306.16400` alone appears in 326 construction
strings.

So the tag is computed. `iso_check.py` in this directory decides permutation equivalence
of the given generating sets using nauty's canonical form of the typed Tanner
graph, and re-verifies every hit by mapping row spaces with the recovered
qubit permutation. `derived.json` is that output, bucketed:

| bucket | meaning |
|---|---|
| `literature` | isomorphic to a published code, with source, reference, and the matched id |
| `parameters_only` | a published code shares its parameters but ships no matrices, so equivalence is undecided |
| `no_match` | nothing in the index matches |
| `not_derived` | the index has not been run against this entry at all; general stabilizer entries stay here, since the checker decides CSS pairs only, and the tracking issue lists them apart |

## Coverage is a state, not an error

Regenerating needs the literature index, which is not shipped, so nobody
merging a code PR can reconcile the table. Requiring it to cover `codes/`
exactly therefore turned `main` red on the first code merge and blocked the
people least able to fix it (issue #2391).

So a board entry the index has not seen gets its own bucket, `not_derived`,
distinct from `no_match`. `--top-up` adds those rows and drops rows for
entries that have left the board; it needs neither the index nor pynauty.
A `literature` row whose entry was renamed moves with it (see "A distance
revision keeps a literature verdict").
Nobody runs it by hand: the `provenance-top-up` workflow runs it on `main`
every Monday and commits the result, and a code PR gets a warning annotation
from `verify.yml` with the number of entries the table has not seen
(advisory; nothing to do in the PR). `--residual` writes the list of
`not_derived` entries, which the same workflow keeps in a tracking issue,
because only an index run (`--from-matches` with `--covered`) clears it
(issue #4023).

`--check` hard-fails only on what is wrong: an unknown bucket, `literature`
with no evidence or with no source that `sources.json` lists under
`literature`, or counts that disagree with the entries. Staleness is
reported loudly and exits 0.

## The board screen: what the repository can settle without the index

`board_screen.py` compares every CSS entry with the board's own reference
set, the 355 entries seeded from the literature (`provenance.origin:
baseline`) plus the entries the index already matched (bucket `literature`
above), using the two primitives the gate uses for dedup: the exact
fingerprint (`css_fingerprint` in `verify/qldpc_verify.py`, the reduced row
echelon forms of H_X and H_Z) and the Weisfeiler-Leman signature of the typed
Tanner graph (`signature`, invariant under qubit permutations). `board_screen.json`
is the record, one verdict per entry (issue #4024):

| verdict | meaning | what to do with it |
|---|---|---|
| `exact_match` | the fingerprint equals a reference entry's: the same stabilizer group on the same labels | the entry is that code |
| `review` | the WL signature equals a reference entry's and the fingerprint does not | a review item, not a verdict; each pair is listed, with the permutation audit's decision (`research/audits/permutation_audit-<date>.json`: `equivalent`, `inequivalent`, `gb_family_no`, `undecided`) where it has one |
| `distinct` | the WL signature matches no reference entry | not permutation-equivalent to any seeded or literature entry on this board; says nothing about codes the board does not carry |

Reference entries are screened against the rest of the reference set.
Stabilizer (non-CSS) entries are outside the screen, as they are outside the
derived table. `distinct` is a statement about the board, not a novelty claim,
and nothing here changes an entry's `novelty` value or any ranking; the
index-only backlog stays in `derived.json` as `not_derived`.

```
# rescreen the board (needs numpy, not the index) and validate the record
python research/provenance/board_screen.py run
python research/provenance/board_screen.py check
```

## What `no_match` does not mean

It does not mean the code is new. Two different sparse generating sets of the
same stabilizer group can have non-isomorphic Tanner graphs, so a non-match is
"not found in this index", not "not published". Any count that reads
`no_match` as a novelty claim is overstating it.

## Building the index

The index is built on your machine from public sources and is never committed
or uploaded (issue #10818):

```
# 1. download the pinned files (34 MB) and build the index (about 320 MB, two minutes)
uv run python research/provenance/build_index.py

# 2. compare the board with it (needs pynauty)
uv run --extra research python research/provenance/iso_check.py
```

Both write to `research/out/literature-index/`, which git ignores; `--out` and
`LITERATURE_INDEX` name another directory. The second command also writes
`covered.json`, the list of entries it compared, for `--covered`, and prints
the `derive_provenance.py` command that comes next.

`index_sources.json` lists what is downloaded: for each repository the commit,
the size and SHA-256 of every file, the paper, the licence it states, and how
many codes each source yields. The build fails if a file or a count differs.
It never executes, unpickles or extracts a download, and it leaves out a code
whose checks do not commute or whose number of logical qubits is not the one
its source states; `index_manifest.json` in the output lists those.

| source | codes | paper |
|---|---|---|
| `lin_pryadko_2bga_abelian`, `lin_pryadko_2bga_nonabelian` | 72,637 | arXiv:2306.16400 |
| `lee2026_bicycle_race` | 12,448 | arXiv:2610.13880 |
| `lee2026_bicycle_race_update` | 7,487 | the same database, codes added on 2 November 2026 |
| `qcode_discovery_bb` | 223 | arXiv:2606.02418, the catalogue tables only |
| `liang2025_twisted_tori` | 75 | arXiv:2503.03827 |
| `wang_pryadko_gb` | 72 | arXiv:2203.17216 |
| `okada_kasai2026_pp` | 68 | Okada and Kasai, canonical logical bases |
| `symons2025_bb_covers` | 30 | arXiv:2511.13560 |
| `tripier2026_walking_cat` | 23 | arXiv:2604.19481 |
| `bhardwaj2026_yarn` | 15 | arXiv:2607.28795 |
| `bravyi2024_bb` | 8 | arXiv:2308.07915 |
| `lu2026_weight8_bb` | 1 | arXiv:2609.06572 |

The first index also held codes of qecdb.org and of arXiv:2503.22071, which
have no public file to pin, so this index does not reproduce every match in
`derived.json`.

The archive of arXiv:2306.16400 states no licence: download it, do not
redistribute it. That is one reason the built index must not be attached to a
release or a CI artifact. The archive names group elements by their position
in GAP's list, so `group_tables.jsonl.gz` holds the 939 groups it uses, written
by `group_tables.g`; nobody needs GAP to build the index.

To add a paper: add its files to `index_sources.json`, a reader for them to
`READERS` in `build_index.py`, its reference and date to `sources.json`, and a
test on one known code. Add published codes only, never output of a search of
this project.

## Why the source list is separate

`sources.json` says which index sources are published work. This matters
because the index also holds **this project's own deep-search output**, added
so internal duplicates get caught. A match against `deep_search_2026-09` means
a code was found here, and reporting it as literature would invert the claim
the whole tag exists to make. 33 such rows were present the first time this
ran.

A source that appears in the index but in neither list is reported and treated
as not-literature, so adding an index source can never silently promote board
entries.

To take a source back, move it to `not_literature` and merge a run in the same
pull request: a merge drops every recorded match whose source is no longer
listed under `literature` or `parameters_only`, and a row left without a match
takes the run's verdict. Without the index, merge an empty run, a
`--from-matches` file with only the header line and a `--covered` file holding
`[]`; the row then becomes `not_derived`. Until that is done, `--check` fails
on each `literature` row with none of its sources listed under `literature`.

## A run is merged, never substituted

The first literature index is retired: nobody can rerun it, and its successor
cannot reproduce every verdict. It has no access to qecdb.org, and the script
that matched parameters (the source of the `parameters_only` rows) was never
committed. `--from-matches` therefore merges a run into the table (issue
#10818):

| the run says | what happens to the row |
|---|---|
| a published match | it replaces the old verdict |
| no match | `no_match` or `not_derived` becomes `no_match`; `literature` and `parameters_only` stay |
| nothing (the entry is not in `--covered`) | the row stays |

A verdict of the first index that stays is marked `"index": "retired"`: read
it as recorded evidence that cannot be rechecked today. `--covered` is
required, since a run that does not say what it looked at would turn unchecked
entries into cleared ones, and a general stabilizer entry never becomes
`no_match`, because the checker cannot decide it. The command prints every
kind of change and the verdicts it kept.

If `sources.json` has a date for a source under `published`, the match carries
it. A match says that two codes are the same, not which came first: compare
the date with the entry's `provenance.date` before reading an entry as a
reproduction.

### A distance revision keeps a literature verdict

A distance revision renames the entry and keeps its checks, and an isomorphism
does not depend on d. Each `literature` row therefore stores `checks_sha256`,
the hash of the checks it was recorded for (the same hash the certificates
use). `--top-up` and `--from-matches` move the row to the entry with the same n
and k that has exactly those checks now. If the checks changed in any way
except row order, the row does not move and the new slug starts at
`not_derived`. A `parameters_only` row never moves, because its (n, k, d) no
longer matches. A row without the hash gets it at the next top-up, if its
entry is still on the board.

## Regenerating

```
# 1. run the isomorphism check (needs pynauty, networkx, and the index)
LITERATURE_INDEX=/path/to/index python research/provenance/iso_check.py

# 2. merge its output into the table (step 1 writes both files beside the index)
python research/derive_provenance.py \
    --from-matches isomorphism_matches.csv \
    --covered covered.json

# validate the committed table against codes/ (needs neither)
python research/derive_provenance.py --check

# reconcile coverage after codes/ changes (needs neither)
python research/derive_provenance.py --top-up

# list the entries only an index run can settle (the tracking-issue body)
python research/derive_provenance.py --residual body.md
```

`iso_check.py` and `iso_common.py` are vendored from this project'"'"'s `novelty`
working repository so the method is reviewable here rather than taken on
trust. The literature index they read stays out of the repository (see
"Building the index"). The board side reads `codes/` directly, so the
checker runs against any checkout.

Use the `covered.json` of the same run. A list made from `codes/` afterwards
would also name the entries merged since and the ones `iso_check.py` could not
load, and the merge would record them as checked.

The table is keyed by slug and lives here rather than inside each
`codes/*.json`, because a derived field written into a submission document
would drift from its derivation the moment the index grows.

Nothing here gates a submission. `verify/` is untouched; this only reports.
