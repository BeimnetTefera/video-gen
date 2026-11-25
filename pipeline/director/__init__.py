"""Director: the story agent.

Edits storyboard.json from a plain-language instruction, or interviews the user
to draft a new one. Every change is validated, shown as a diff and saved only
after the user says yes. Never invents facts about the real memory.
Reads: storyboard.json. Writes: a new version, old one kept in storyboard_history/.
"""
