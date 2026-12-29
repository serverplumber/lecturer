from cement import Controller

from kinds import load_type
from lecturer.arguments import _OUTPUT_ARGUMENT, _SECTIONS_ARGUMENT, _VARIANT_ARGUMENT
from lecturer.phases import _performance, _recite_phase, _section_skip
from lecturer.workdir import _existing_workdir


class Recite(Controller):
    class Meta:
        label = "recite"
        stacked_on = "base"
        stacked_type = "nested"
        help = "3. speak redactions/<variant>/ into audio/<variant>/"
        description = (
            "Synthesise the redacted script into one WAV per section. "
            "Unchanged sections (by content signature) are kept; apparatus "
            "sections are skipped unless --sections says otherwise."
        )
        arguments = [
            _OUTPUT_ARGUMENT,
            _VARIANT_ARGUMENT,
            _SECTIONS_ARGUMENT,
            (
                ["--engine"],
                {
                    "help": "kokoro, or fish, which gives each speaker the voice "
                    "named in the work dir's voices.toml",
                    "dest": "engine",
                    "choices": ["kokoro", "fish"],
                    "default": "kokoro",
                },
            ),
            (
                ["--notes"],
                {
                    "help": "fish: act on the script's delivery notes",
                    "action": "store_true",
                    "dest": "notes",
                },
            ),
            (
                ["--no-descriptions"],
                {
                    "help": "leave out the descriptions of pictures (words the book "
                    "prints as pictures are still read)",
                    "action": "store_false",
                    "dest": "descriptions",
                },
            ),
            (
                ["--voice"],
                {
                    "help": "Kokoro voice, or a blend like af_kore+af_aoede "
                    "(weighted: af_kore:2+af_aoede:1)",
                    "dest": "voice",
                    "metavar": "VOICE",
                    "default": "af_kore+af_aoede",
                },
            ),
            (
                ["--speed"],
                {
                    "help": "speech rate multiplier (0.5-2.0)",
                    "dest": "speed",
                    "metavar": "FACTOR",
                    "type": float,
                    "default": 1.0,
                },
            ),
        ]

    def _default(self):
        directory = _existing_workdir(self.app)
        if directory is None:
            return
        script = _performance(self.app, directory)
        if script is None:
            return
        _recite_phase(
            self.app,
            directory,
            script,
            self.app.pargs.variant,
            skip=_section_skip(load_type(directory), self.app.pargs.sections),
            engine=self.app.pargs.engine,
            notes=self.app.pargs.notes,
            voice=self.app.pargs.voice,
            speed=self.app.pargs.speed,
        )
