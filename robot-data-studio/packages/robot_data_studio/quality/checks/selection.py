"""Select configured signal components without inferring semantics.

Rules address vector components through explicit indices. A vector sample
without configured indices cannot be reduced to a scalar by position, so the
selection fails and the caller reports the item as unavailable.
"""

from __future__ import annotations

from collections.abc import Sequence

from .models import SignalSeries


class SelectionError(ValueError):
    """A rule's indices cannot select components from the supplied samples."""


def select_components(
    series: SignalSeries,
    indices: Sequence[int] | None,
    label: str,
) -> tuple[tuple[float, ...], ...]:
    """Return one tuple of selected components per sample."""
    if indices is None:
        widths = {len(sample) for sample in series.values}
        if widths - {1}:
            width = max(widths) if widths else 0
            raise SelectionError(
                f"{label} has {width}-component samples but the rule declares no indices; "
                "dimension semantics are never inferred from array position"
            )
        return tuple((sample[0],) for sample in series.values)
    selected = tuple(indices)
    if not selected:
        raise SelectionError(f"{label} declares an empty index selection")
    required = max(selected) + 1
    for position, sample in enumerate(series.values):
        if len(sample) < required:
            raise SelectionError(
                f"{label} sample {position} has {len(sample)} components; "
                f"index {max(selected)} cannot be selected"
            )
    return tuple(tuple(sample[index] for index in selected) for sample in series.values)
