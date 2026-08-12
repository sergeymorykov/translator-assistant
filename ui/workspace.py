"""How the window is arranged.

Separated from the window itself, which is about what it publishes and what it
renders. Where the panels sit is a question of its own, and it is the answer
that decides it.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLayout, QSplitter, QVBoxLayout, QWidget

_MIN_FLANK = 340
"""Narrowest either side column is set to, so the answer is not the whole window."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Panels:
    """Everything the workspace arranges."""

    remote: QWidget
    answer: QWidget
    conversation: QWidget
    brief: QWidget
    practice: QWidget
    devices: QWidget


def build_workspace(panels: Panels, controls: QLayout) -> QWidget:
    """Three columns under the session controls, with the answer in the middle.

    The answer is the only thing on screen that is read while somebody is
    waiting, and it is read out loud rather than glanced at. It therefore gets
    the middle column over the full height of the window, so the eyes rest at
    the centre of the screen instead of travelling to a corner for every reply.
    Everything else is arranged around it: what was said and the log on the
    left, the notes and the settings on the right.
    """
    left = _conversation_column(panels)
    right = _side_column(panels)
    columns = QSplitter(Qt.Orientation.Horizontal)
    columns.addWidget(left)
    columns.addWidget(panels.answer)
    columns.addWidget(right)
    # Equal flanks, and every pixel a wider window brings goes to the middle:
    # that is what keeps the answer in the centre of the screen rather than
    # merely between the other two. The width is taken from whichever flank
    # needs more, so neither is squeezed to achieve it - and the same floor goes
    # on both, or a window narrow enough to squeeze them squeezes only the one
    # that can give, and the centre moves.
    flank = max(left.minimumSizeHint().width(), right.minimumSizeHint().width(), _MIN_FLANK)
    left.setMinimumWidth(flank)
    right.setMinimumWidth(flank)
    columns.setSizes([flank, 2 * flank, flank])
    columns.setStretchFactor(0, 0)
    columns.setStretchFactor(1, 1)
    columns.setStretchFactor(2, 0)

    root = QWidget()
    layout = QVBoxLayout(root)
    layout.addLayout(controls)
    layout.addWidget(columns, stretch=1)
    return root


def _conversation_column(panels: Panels) -> QSplitter:
    """What the other person said, and the record of the meeting under it."""
    column = QSplitter(Qt.Orientation.Vertical)
    column.addWidget(panels.remote)
    column.addWidget(panels.conversation)
    column.setStretchFactor(0, 2)
    column.setStretchFactor(1, 1)
    column.setSizes([430, 290])
    return column


def _side_column(panels: Panels) -> QWidget:
    """The notes, the rehearsal and the devices, in the order they are used."""
    column = QWidget()
    layout = QVBoxLayout(column)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(panels.brief, stretch=1)
    layout.addWidget(panels.practice)
    layout.addWidget(panels.devices)
    return column
