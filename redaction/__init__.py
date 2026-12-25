"""The layers that rework extracted text into a script for the TTS to perform.

Which layers run, and in what order, is each kind of text's own business: see
``kinds/``.
"""

from redaction.base import ANCHOR, Manner, Pause, Redactor, Script, ScriptSection, Utterance
from redaction.cantillation import Cantillator, point
from redaction.elocution import (
    BARE_AUTHORS,
    Elocutor,
    NearMiss,
    System,
    bare_author_system,
    default_systems,
)
from redaction.estimate import (
    Estimate,
    check_budget,
    estimate_gloss_cost,
    price_tokens,
    render_estimate,
)
from redaction.gloss import Glossator, RevertedParagraph, ensure_synopsis
from redaction.interpret import TongueInterpreter
from redaction.mend import SeamMender
from redaction.notation import find_notation
from redaction.providers import (
    DEFAULT_MODELS,
    PROVIDERS,
    TAGGING_MODELS,
    Provider,
    ProviderError,
)
from redaction.tongues import LanguageTagger
from redaction.weave import FootnoteWeaver, NoteDropper

__all__ = [
    "ANCHOR",
    "BARE_AUTHORS",
    "DEFAULT_MODELS",
    "PROVIDERS",
    "TAGGING_MODELS",
    "Cantillator",
    "Elocutor",
    "Estimate",
    "FootnoteWeaver",
    "Glossator",
    "LanguageTagger",
    "Manner",
    "NearMiss",
    "NoteDropper",
    "Pause",
    "Provider",
    "ProviderError",
    "Redactor",
    "RevertedParagraph",
    "Script",
    "ScriptSection",
    "SeamMender",
    "System",
    "TongueInterpreter",
    "Utterance",
    "bare_author_system",
    "check_budget",
    "default_systems",
    "ensure_synopsis",
    "estimate_gloss_cost",
    "find_notation",
    "point",
    "price_tokens",
    "render_estimate",
]
