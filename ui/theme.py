"""Visual style.

Kept in one place so panels contain layout and behaviour only. The two text
sizes matter: the prompt has to be readable at a glance while the user is
speaking.
"""

from __future__ import annotations

from typing import Final

STYLESHEET: Final = """
QGroupBox {
    font-weight: 600;
    border: 1px solid palette(mid);
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}

QLabel#primaryText {
    font-size: 20px;
    line-height: 150%;
}

/* Secondary text is set apart by size and italics rather than by a palette
   colour: palette(dark) is unreadable on a dark theme background. */
QLabel#secondaryText {
    color: palette(text);
    font-size: 13px;
    font-style: italic;
}

QLabel#caption {
    color: palette(text);
    font-size: 11px;
}

QLabel#playbackState {
    color: palette(text);
    font-size: 12px;
    font-style: italic;
    min-width: 190px;
}

QLabel#latency {
    font-family: monospace;
    padding: 0 6px;
}

QLabel#latency[over="true"] {
    color: #b23c17;
    font-weight: 600;
}

QLabel#health[degraded="true"] {
    color: #b23c17;
}

QProgressBar {
    border: 1px solid palette(mid);
    border-radius: 4px;
    background: palette(base);
}

QProgressBar::chunk {
    background-color: #3d7c47;
    border-radius: 3px;
}

QProgressBar[weak="true"]::chunk {
    background-color: #b23c17;
}

QListWidget {
    font-size: 13px;
}
"""

READING_TEXT_STYLE: Final = """
QPlainTextEdit {
    font-size: 21px;
    line-height: 165%;
    padding: 24px;
}
"""
"""A text the user reads out loud rather than glances at.

Larger and looser than anything else in the interface, because it is read at
speaking pace by someone who must not lose their place in it.
"""

SPOKEN_WORD_STYLE: Final = "background-color: #ffd54a; color: #1a1a1a; border-radius: 3px;"
"""Highlight of the word the prompter is pronouncing.

Not part of the stylesheet above: the highlight lives inside the rich text of a
label, and a Qt stylesheet does not reach in there. Both colours are stated
explicitly so the pair stays readable on a light and a dark theme alike.
"""
