# Seed selection

Seed papers are the starting points for a reference-network expansion. They
are not the same thing as the papers that the expansion may eventually suggest.

## When the user already has papers

Use the user's exact Zotero keys, titles, or collection as the initial pool.
Keep a paper as a seed when it contributes at least one of these:

- a direct treatment of the scientific question;
- the main material, deposit, process, or setting;
- a method or dataset needed to test the question;
- a competing interpretation that the paper must be compared against.

Remove only obvious duplicates or papers outside the stated scope. Do not
replace user-confirmed papers merely because a title score is lower.

## When the user has only a topic

Search for an exact or closely related Zotero collection first, then search the
library by title, tags, metadata, and semantic similarity. Collection membership
is stronger scope evidence than a global semantic rank; semantic indexes can be
stale or biased by notes and tags from another project.

Before proposing seeds, inspect each candidate's DOI, PDF attachment, existing
Reference result note, and Reference state tags. Search and state the topic in
the languages used by the library and candidate titles; for a Chinese topic with
mostly English papers, include concise English concept equivalents in the
research profile.

If there are no usable items, report that reference expansion cannot start from
the local library yet; do not invent a citation graph. The user can add one or
more papers to Zotero and rerun the workflow.

Propose seeds using this order:

1. direct scientific fit;
2. coverage of distinct conceptual or methodological branches;
3. clear bibliographic metadata and an accessible source;
4. citation or recurrence signals as tie-breakers only.
5. an executable source route: DOI for unattended Crossref extraction, or a PDF
   that the user can explicitly open for current-Reader extraction.

There is no fixed seed count. Stop when adding another paper mostly repeats the
same branch or does not change the expected reference network. State the seed
keys, represented branch, source route, and short reason for each before queuing
extraction. A no-DOI paper that is not the current Reader is deferred, not a
failed extraction.

## What the seed stage does not decide

Seed selection does not decide which extracted candidates should be imported.
After extraction, evaluate candidates separately using the active scientific
question, source occurrences, metadata, abstract or full text when available,
and the current Zotero library status.
