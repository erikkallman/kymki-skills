# Suggest commits without using Git

Every Work Slice returns one Commit Suggestion: an imperative subject describing
the delivered behavior in at most 72 characters, without a trailing period,
unless the repository documents another convention. The Implementation Skills
and Coordination Tool never invoke Git or create commits. This gives up Git
diffs, branches, and automatic history management to keep repository history
entirely under the user's control.
