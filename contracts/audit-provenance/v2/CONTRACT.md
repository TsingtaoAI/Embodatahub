# Audit provenance contract v2 (repo-owned profile)

This directory defines a **repo-owned, versioned v2 profile**. It deliberately
does **not** claim conformance to any external Appendix C text: that standard
was not supplied to the repository, and no field is invented on its behalf.

The v2 profile reuses the complete semantic field set of the v1 contract
(`asset_type`, `asset_id`, `source`, `generators`, `signals`, distilled-signal
evidence, and mixed-export audits) and adds one explicit profile discriminator:

- `schema_version` must be exactly `2.0` for asset provenance documents.
- `profile` (or one of the accepted profile aliases) must be exactly
  `rds-repo-owned-v2`.
- Unknown fields are rejected at every object level. v1's forward-compatible
  unknown-field tolerance does not apply to v2.

Mixed-export audit records omit `schema_version` for backward compatibility
with the v1 artifact shape, but a v2 record must carry the same `profile`
discriminator and obey the same strict field policy.

All v1 gates remain in force: `unclassified` is read-only, synthetic/mixed
assets require generators, distilled signals require producer, teacher refs,
calibration refs and human review status, export counts must sum to the total,
and origin proportions must match the counts.

Any v2-like declaration that is not exactly this registered profile is
rejected and audited as an unsupported profile. This is fail-closed by design.
