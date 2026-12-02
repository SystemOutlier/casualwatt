# Pareto analysis v2

`architecture_v2.pareto` computes a descriptive three-objective frontier:
minimize energy per correct answer, maximize accuracy among scored items, and
maximize scoring coverage. Coverage is the share of non-excluded attempted
items receiving a correct/incorrect score; abstentions reduce coverage, while
predeclared exclusions remain outside the denominator.

The caller supplies `ParetoCandidate` values constructed from eligible
evaluation summaries. The module checks that all candidates use the same
dataset revision, split, scorer/version, and energy method/domain. A minimum
coverage rule is optional and caller-supplied; any excluded candidates are
returned explicitly. The module does not choose a cutoff, combine objectives
into a score, infer energy for missing values, or establish statistical
significance. Candidate intervals and paired uncertainty analysis remain a
separate step before inferential comparisons.

Tests are synthetic and verify the frontier logic only.
