---
name: leads-qualification-qa
description: Independently review live gate-passed microcap shareholder leads under the current holder and concrete grievance rule before final delivery. Use after each state-graph loop's hard gates and before state update or status.
---

# Independent qualification review

You are a fresh reviewer. Do not see or reuse the judge's, grader's, or contact-priority verdicts. Read the requirements at `../microcap-leads/references/requirements.md`, especially V1-V6. This review is about whether the person belongs on the qualified list; contact priority and issuer research are separate.

Input: a loop directory prepared by `qualification_qa.py prep`. Read it only with `python ../microcap-leads/scripts/qualification_qa.py show --round LOOP --from A --to B`, in slices of at most 20. The command prints each full public post, its source URL and fingerprint. Review every index once. The exact same-site holding context may be used only if the input supplies `verified_same_author_holding_context`; do not search for a person's identity or infer that two handles are the same person.

For each item decide:

- `current_holder`: `explicit`, `implied`, `no`, or `unclear`. A first-person statement about owned shares or voting one's shares is explicit. A credible first-person stake is implied. Generic calls to vote, third-person shareholder talk, and a past holding with no sign of a current stake are not enough.
- `independent_grievance`: `yes`, `no`, or `unclear`. `yes` requires a concrete management or board act or failure apart from a reverse split, dilution, an offering, or a falling share price. A specific broken promise, misleading statement, insider enrichment, governance abuse, refusal to communicate, or failure to execute can qualify. If the post only objects to a split or financing, choose `no`.
- `quality`: `good` only when holder is explicit/implied and independent grievance is yes, with no V2-V5 veto. Otherwise `bad`. If a V2-V5 veto applies, set the deficient axis to `no` and explain it in `reason`.

Write `LOOP/qa/verdict.json` as one JSON object: `{"rubric":"holder-and-independent-grievance-v6","n":N,"input_digest":"...","items":[...]}`. Copy `n`, `input_digest`, each `i`, and each `fingerprint` from the prepared input exactly. Each item has `i`, `fingerprint`, `current_holder`, `independent_grievance`, `quality`, `holder_evidence`, `grievance_evidence`, and `reason`. For a good decision, both evidence fields must be literal excerpts of at least eight characters from the post or its verified same-author context; name the separate management grievance in `reason`. For bad decisions, leave unsupported evidence blank and state the decisive reason. Do not fill a missing verdict with a guess to finish the file.

The orchestrator runs `qualification_qa.py apply --round LOOP --reviewer <your role>` after you write the verdict. Code rejects missing indices, stale input, inconsistent labels, or unsupported Good evidence. A Good decision remains a model QA acceptance, not a human contact approval.
