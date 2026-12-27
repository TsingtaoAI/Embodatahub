# P0/P1 acceptance sign-off

The sign-off inventory is built from §§2.1–2.4 of
`local/P0_P1_最终确认报告.md` v3.2. It contains 64 required items: docx P0/P1
27/19 and PDF P0/P1 10/8. The v3.2 reported implementation state is kept
separate from current code verification and formal acceptance; both start as
`unverified`. F1.1 baseline, seven numbered P2 items, and two unnumbered P2
items are listed outside the required scope.

Batch grouping follows the five delivery batches defined in the OpenSpec change
`close-p0-p1-delivery-gaps` (`design.md` Delivery Batches and `tasks.md` 实施批次).
Each item is assigned to exactly one batch, and each batch acceptance record
lists the batch id, delivery batch name, task ids (`tasks`), skipped tasks
(`skipped_tasks`), evidence references (`evidence`), acceptance result
(`result`), covered items and blockers. The manifest records the item-to-batch
assignment and the registered skipped tasks.

| Batch | Design tasks | Scope | Items |
| --- | --- | --- | --- |
| 1 | 1–3, 10.1–10.2 | P0 events, detection semantics and review | F1.3, F2.1–F2.7, F3.6, F4.4, F5.1, F5.4, R2.1–R2.3 |
| 2 | 8–9 | Main-site integration | F8.1, F9.1–F9.3, F10.1–F10.3, R1.2, R1.3, R6.2, R6.3 |
| 3 | 5, 10.3 (MotionCore part) | MotionCore production and `mc.*` signals | F9.4, R3.2, R3.4, R6.1 |
| 4 | 4, 6, 7, 10.3 (operator part), 10.4 | P1 annotation, batch and model pipeline | F1.4, F1.5, F3.1–F3.5, F3.7, F4.1–F4.3, F4.5, F5.2, F5.3, F6.1–F6.5, F7.1–F7.3, F8.3, R3.1, R3.3, R4.2, R4.3 |
| 5 | 11–12 | Acceptance evidence and sign-off | F1.2, F1.6, F8.2, R1.1, R1.4, R2.4, R4.1 |

Batch 3 contains R6.1 and the related MotionCore items. R6.1 and Batch 3 stay
`unavailable` until written provider confirmation and a production artifact
exist; the current MotionCore confirmation file is pending.

Task 11.7 (real-browser long-episode performance validation) is skipped by user
instruction. It is recorded in the manifest and Batch 5 under `skipped_tasks`
with `status: "skipped"` and a reason, and it is not counted as completed. The
sign-off result lists `skipped_tasks` and emits a `task_skipped` blocker for
each skipped task, so the skipped task remains visible in the final delivery
review and never silently becomes an acceptance pass. The 64-item P0/P1 count
is unchanged.

Initialize one immutable manifest, one decision register, five separate batch
acceptance records, and a blocked sign-off record:

```sh
python robot-data-studio/scripts/acceptance_signoff.py initialize \
  close-p0-p1-delivery-gaps --artifact-dir local/acceptance-artifacts
```

Re-evaluate the latest records after updating code verification, acceptance
evidence, decisions, or MotionCore written confirmation:

```sh
python robot-data-studio/scripts/acceptance_signoff.py check \
  close-p0-p1-delivery-gaps --artifact-dir local/acceptance-artifacts
```

The command exits with status 2 while blocked. Sign-off is approved only when
all 64 items have verified code, accepted evidence, all five batch records use
the delivery batch names and task ids, have `result: "accepted"` with non-empty
`evidence`, all requirement decisions are confirmed, no task is skipped, and
R6.1 has complete written MotionCore confirmation. Batch records missing
`tasks`, `evidence`, `result`, `skipped_tasks`, or using the old capability
batch names are reported as blockers.
