# FieldDictionary contract v1

## Normative ownership

- `openspec/changes/complete-platform-improvement-backlog/specs/field-dictionary-registry/spec.md` owns canonical field declarations, consumption at validation and annotation boundaries, dataset-level consistency reporting and dictionary/profile version binding.
- The JSON Schema, fixtures and this directory are derived language-neutral artifacts. They do not add requirements that are absent from the spec delta.
- Python parsing and digest helpers live in `robot_data_studio/quality/field_dictionary.py`; the TypeScript validator lives in `packages/api-dto/src/field-dictionary/validate-field-dictionary.ts`.

## Dependency direction

`spec delta` → `schema + fixtures` → `Python and TypeScript validators` → `validation and annotation services`.

The shared schema and fixtures are the agreement point between Python and TypeScript. Both validators reject incomplete declarations, unknown properties and conflicting declarations without reading datasets, configuration or storage.

## Document shape

A dictionary document carries `schema_version: "1.0"`, a non-empty `dictionary_id`, a non-empty `version` and a non-empty `fields` array. Each field declaration requires:

| property | contract |
| --- | --- |
| `path` | canonical non-empty field path |
| `semantics` | non-empty semantic label such as `pose` or `gripper_command` |
| `unit` | declared physical or signal unit |
| `axis` | declared coordinate axis or axis ordering |
| `sampling_rate_hz` | finite sampling rate strictly greater than zero |
| `range` | inclusive `{min, max}` with finite bounds and `min <= max` |
| `action_target` | boolean action-target declaration |

## Cross-field rules

JSON Schema cannot express uniqueness by `path`, conflicting declarations or ordered range bounds. Both validators enforce these identically:

- canonical `path` values must be unique; duplicate declarations are rejected;
- a repeated path with any differing `semantics`, `unit`, `axis`, `sampling_rate_hz`, `range` or `action_target` is rejected and reports the path and conflicting property names;
- `range.min` must not exceed `range.max`;
- `sampling_rate_hz` must be finite and greater than zero;
- whitespace-only strings are rejected;
- unknown document, declaration or range properties are rejected.

## Digest and versioning

`FieldDictionary.content_digest()` is the SHA-256 of canonical UTF-8 JSON over the normalized document (`sort_keys`, compact separators, no NaN). Version strings are declared by the producer; changing either the version or any declaration content changes the digest. Registration conflict handling across versions is implemented by the service boundary, not guessed here.
