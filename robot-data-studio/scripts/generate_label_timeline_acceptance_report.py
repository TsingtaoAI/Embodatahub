"""Regenerate the LabelTimeline v1 acceptance corpus and unavailable-metrics report."""

from __future__ import annotations

if __package__:
    from .label_timeline_fixture_corpus import main
else:
    from label_timeline_fixture_corpus import main


if __name__ == "__main__":
    raise SystemExit(main())
