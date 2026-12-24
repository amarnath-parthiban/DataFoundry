# 21. Undecided claims are stored beside the selected ones

Date: 2026-12-23. Status: accepted by the maintainer on 2026-12-23. It carries out the undecided tier of the [target design](../project-reinvention/04_MODULE_CAPABILITY_REVIEW.md) (roadmap item S1.1).

## Context

An AnalysisRun kept a candidate only when it was selected. A true Relationship that scored just below the threshold appeared nowhere, so nobody could accept it. Lowering the threshold would show it, but would also give every consumer more wrong joins.

## Decision

- **What is undecided:** a Key or Relationship candidate that scored at least 0.2 but below its selection threshold, where the run selected nothing for its columns. For a Relationship, that means no selected Relationship from the same dependent columns. For a Key, it means no selected Key that contains it or is contained in it. A candidate whose latest Verdict is a reject is not kept, and neither is a Relationship that references a rejected Key. Selection itself is unchanged.
- **How it is stored:** as a row in `claim`, like any other claim, with `tier` `undecided` and a `reason` in the claim's stored JSON. The run's metadata counts the undecided claims and the candidates that scored below 0.2. There is no migration. A claim stored before this has no tier and reads as selected, and its run says that undecided claims were not recorded.
- **Who sees it:** `RunRepository.claims` returns selected claims unless the caller asks for the undecided ones. The report, the CLI's `report` and SchemaGraph ask for them. Export, `run diff`, Intent Compiler, narration and the web page do not, so they work as before.
- **What a Verdict does:** a person accepts or rejects an undecided claim with the same command as any other. An accept lets other modules use it through SchemaGraph, in this run and in later ones that find it again. It never makes a run select it, so an accepted undecided claim is still not exported.

**Amendment (2026-12-24, status: accepted by the maintainer on 2026-12-24, roadmap item S1.2):** the web page asks for undecided claims too. Its Review tab shows them with the selected ones, each with its Evidence and the reason it was not selected, and with the least certain claims first. This is where a Verdict helps most: an accept lets other modules use a Relationship that the run nearly selected. Export, `run diff` and narration still leave them out, and what a Verdict does is unchanged.

## Consequences

- The evaluation reports the recall among shown claims, which are the selected and the undecided ones, next to the recall among selected ones. The pass bars still judge the selected ones only.
- Data Mirage refuses an undecided claim until a person accepts it. After that, the next dataset generated from the run uses it.
- A version of DataFoundry from before this change cannot read a run stored after it, because the stored models refuse fields they do not know.
- A Relationship that scored above the threshold but references a Key the run did not select is in neither tier. The target design sets the band at 0.2 to 0.5.
- `verdict` on an undecided claim that a later run selects carries forward, because both have the same subject.

## Rejected

- **A separate table for undecided claims.** It needs a migration, a second Verdict path and a second Evidence path, for the same data.
- **A list inside the run's metadata.** A Verdict refers to a row in `claim`, so a person could not judge an item of that list.
- **Returning both tiers from every read.** Each consumer would have to remember to leave the undecided ones out.
