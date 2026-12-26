# Write group_tables.jsonl: every group the 2BGA archive of arXiv:2306.16400
# uses, as the right multiplications by a small generating set. Elements are in
# the order of Elements(SmallGroup(n, i)), counted from 0, identity first; that
# order is what the element numbers of the archive refer to.
#
# PAIRS is the list of [order, number] pairs, read from the archive's rows:
#
#   echo 'PAIRS := [[5,1],[6,1]]; Read("research/provenance/group_tables.g"); QUIT;' | gap -A -q -b
#   gzip -9n group_tables.jsonl
#
# The committed file was written by GAP 4.16.1 with smallgrp 1.7.0.
out := OutputTextFile("group_tables.jsonl", false);
SetPrintFormattingStatus(out, false);
for pair in PAIRS do
  G := SmallGroup(pair[1], pair[2]);
  el := Elements(G);
  gens := List(SmallGeneratingSet(G), s -> List([1..Length(el)], j -> Position(el, el[j] * s) - 1));
  line := Concatenation("{\"gap_id\":[", String(pair[1]), ",", String(pair[2]), "],\"generators\":", String(gens), "}");
  RemoveCharacters(line, " ");
  AppendTo(out, line, "\n");
od;
CloseStream(out);
