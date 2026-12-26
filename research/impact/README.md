# impact: who uses the QEC Challenge, and how we would know

The metrics for issue #12007. Technical output (codes, certificates) says what
the project produced; it does not say that anyone outside uses it, so the two are
reported separately. No metric has a target: a target needs a baseline first.

## Definitions

* **North star:** the number of independent external research teams with
  evidence-backed use in the last 12 months.
* **Adopter:** a team outside the core team that used the data, the verifier, the
  CLI or a result in its own research, software or teaching. A page view, a star, a
  download, a passing citation or a code submission alone is not adoption. A team
  counts once, however many people or accounts it has.
* **Repeat adopter:** an adopter with separate evidence of use in at least two
  calendar quarters of the same 12 months.
* **Evidence levels.** *Confirmed:* a public paper, repository or document that
  shows the use, and that a second person can open. *Self-reported:* the team says so,
  with no public link. *Inferred:* a signal that suggests use, such as a dependency
  search hit or a returning contributor. The north star is the confirmed count, with the
  self-reported count beside it. Inferred use is never added to either.
* **External** (GitHub accounts): not a bot, not a code owner, and not an owner,
  member or collaborator according to GitHub. `baseline.py` applies this rule.

## Metrics

Owners are roles. The impact lead is whoever runs the quarterly update.

| # | Metric | Definition | Unit | Period | Source | Owner | Known limitation |
|---:|---|---|---|---|---|---|---|
| 1 | Independent adopters (north star) | adopters, by evidence level | teams | rolling 12 months | evidence register (does not exist yet) | impact lead | misses use nobody reports or links |
| 2 | Repeat adopters | repeat adopters as defined above | teams | rolling 12 months | same | impact lead | continuous use with one piece of evidence counts once |
| 3 | Research outputs | papers, preprints and theses that use the project, not only cite it | outputs | rolling 12 months | literature check, read by a person | impact lead | use without a citation is not found |
| 4 | Downstream integrations | outside software or datasets that depend on the data, verifier or CLI | projects | at the report date | public repositories | impact lead | private use is invisible |
| 5 | External contributors | external accounts with a merged pull request | accounts | rolling 12 months | GitHub | community maintainer | an account is not a person or a team; membership is read as of today |
| 6 | New and returning contributors | first merge ever in the month, or a merge in an earlier month too | accounts | month | GitHub | community maintainer | recent months have had less time to return |
| 7 | External share and concentration | external share of merged pull requests; the most active one and five accounts' share of those | percent | rolling 12 months | GitHub | community maintainer | pull requests differ in size, and many are automated |
| 8 | Submissions merged | pull requests that add an entry to `codes/` | pull requests | month, 12 months | git history | board maintainer | volume, not quality; some entries are removed later |
| 9 | Distances certified exact | entries with d >= 2 whose exact certificate matches the current distance, by board | entries | at the report date | `codes/`, `certs/` | board maintainer | small codes are easier to certify, so the share follows the mix |
| 10 | Distances lowered | renames of an entry to a lower d, at most one per rename | events | month, 12 months | git history | board maintainer | misses refutations before merge and one-side changes that keep d; a late rename counts when it lands |
| 11 | Repository traffic | views and clones, total and unique | views, clones | day | GitHub traffic API | site maintainer | 14 days only, push access needed, includes bots; unique counts cannot be summed |
| 12 | Site traffic | visitors and page views | visitors, views | month | the site's Plausible account | site maintainer | awareness only; blocked scripts are not counted |

Metrics 1 to 4 are adoption, 5 to 7 community, 8 to 10 technical output, 11 and 12
awareness. Volunteer hours and monetary equivalents are left out on purpose.

## Reports from teams

A team can report its use with the
[use report form](https://github.com/unitaryfoundation/qldpc-challenge/issues/new?template=use-report.yml).
It opens a public issue whose title starts with "Use report:". At each quarterly update the
impact lead reads the new ones and decides, for each:

1. **Does it count?** The team is an adopter as defined above, at least one kind of use
   is selected, and the use falls in the last 12 months. A team that is already counted
   is not counted again.
2. **At which level?** *Confirmed* if a second person opened the public link and it shows
   the use. *Self-reported* if there is no link, or the link does not open or does not show
   the use. A report is never *inferred*. A self-reported team moves to confirmed, and is
   no longer self-reported, once such a link exists.
3. **Is it a repeat adopter?** One report is one piece of evidence, for one quarter. "We
   still use it" does not add a second one: that takes a new report, or new public
   evidence, from another calendar quarter.
4. **May we name the team?** Only if the last answer is yes. Otherwise count it, and put
   neither its name nor a link to its issue in a committed file.

## Quarterly update

The latest baseline is [`baseline-2026-12-25.md`](baseline-2026-12-25.md). To make the next one:

1. Check out main, and make a full-history clone without file contents (about 40 MB) with
   the command in the docstring of `baseline.py`.
2. Run `uv run --frozen python research/impact/baseline.py --history <history> > research/impact/baseline-<date>.md`.
   It takes about two minutes, needs an authenticated `gh`, and writes nothing else.
   A token that can see organization membership is needed to compare with earlier runs.
3. The script prints metrics 1 to 4, 11 and 12 as not measured. Replace a row only when the
   evidence was collected, and give its date. "Not measured" is not zero.
4. Open a pull request with the new file and keep the old ones: they are the time series.

## Keeping traffic beyond 14 days

GitHub drops traffic data after 14 days, so a quarterly run cannot recover a quarter.
Someone with push access has to save the aggregates at least every 13 days:

```
gh api repos/unitaryfoundation/qldpc-challenge/traffic/views
gh api repos/unitaryfoundation/qldpc-challenge/traffic/clones
```

Keep one row per day (date, views, unique visitors, clones, unique cloners) and drop days
already saved. Nothing in these replies identifies a visitor. Nothing collects them yet:
a scheduled job needs a workflow, which is a Tier 1 change, and whether the figures may be
public is for the maintainers to decide. For the site, copy monthly totals from Plausible
at each quarterly update.

## Privacy

Committed files hold aggregates only: no names, handles, addresses or per-person rows.
A team or an institution is named only if it agreed. Nobody's affiliation is guessed from
an account name or an IP address.
