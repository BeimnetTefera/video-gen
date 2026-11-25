"""Scenes: the pictures.

Keyframes per shot in both aspect ratios, with prompts built in code from the
shot, character and style blocks. Then a moving clip per shot: a Wan 2.2 clip
from Kaggle when one exists, otherwise a Ken Burns move over the keyframe.
Reads: shots, references. Writes: outputs/keyframes/, outputs/shots/.
"""
