"""One cement ``Controller`` per verb, aggregated for ``Lecturer.Meta.handlers``."""

from lecturer.controllers.audition import Audition
from lecturer.controllers.audition_review import AuditionReview
from lecturer.controllers.base import Base
from lecturer.controllers.cast import DraftCast
from lecturer.controllers.classical import DraftClassical, PromoteClassical
from lecturer.controllers.credits import Credits
from lecturer.controllers.estimate import EstimateGloss
from lecturer.controllers.extract import Extract
from lecturer.controllers.figures import DraftFigures
from lecturer.controllers.lexicon import DraftLexicon
from lecturer.controllers.publish import Publish
from lecturer.controllers.readers import FindReaders
from lecturer.controllers.recite import Recite
from lecturer.controllers.redact import Redact
from lecturer.controllers.voices import DraftVoices

# Order matters here, but counterintuitively backwards: cement's
# ArgparseController._setup_controllers resolves siblings nested on the same
# parent (all of these are stacked_on "base") by insert(0, ...)-ing each into
# its resolved list in registration order, which reverses that order in the
# final --help listing. So this list is written in the *reverse* of the
# pipeline sequence it's meant to display — verified against `lecturer --help`
# after each reordering, since the effect isn't otherwise obvious from
# reading cement's source alone.
HANDLERS = [
    Base,
    Credits,
    PromoteClassical,
    DraftClassical,
    DraftLexicon,
    DraftFigures,
    Publish,
    Recite,
    AuditionReview,
    Audition,
    DraftVoices,
    FindReaders,
    EstimateGloss,
    Redact,
    DraftCast,
    Extract,
]

__all__ = [
    "HANDLERS",
    "Audition",
    "AuditionReview",
    "Base",
    "Credits",
    "DraftCast",
    "DraftClassical",
    "DraftFigures",
    "DraftLexicon",
    "DraftVoices",
    "EstimateGloss",
    "Extract",
    "FindReaders",
    "PromoteClassical",
    "Publish",
    "Recite",
    "Redact",
]
