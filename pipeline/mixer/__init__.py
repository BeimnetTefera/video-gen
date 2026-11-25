"""Mixer: the final edit.

Cuts shots together with transitions and a present/flashback grade, places the
narration, ducks the score under it, burns in subtitles, adds the end card,
normalizes loudness and exports 9:16 and 16:9. Never fails on a missing shot:
uses the best available asset and warns.
Reads: approved outputs. Writes: outputs/film/.
"""
