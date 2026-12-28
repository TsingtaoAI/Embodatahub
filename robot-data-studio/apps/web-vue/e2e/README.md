# Browser checks

Run from this directory with `pnpm test:e2e`. Install the browser once with `pnpm exec playwright install chromium`.

The current checks run the standalone Vue app and stub API responses in the browser. They verify UI interaction and submitted request payloads without writing to RDS data. A passing check does not validate the live API, stored records, dataset semantics, or model results.
