from pathlib import Path

from cement import Controller

from kinds import KINDS, TYPE_FILE, KindError, load_type, record_type
from lecturer.arguments import _OUTPUT_ARGUMENT
from lecturer.phases import _extract_phase
from lecturer.workdir import WORKING_TEXT, _reconcile, slugify


class Extract(Controller):
    class Meta:
        label = "extract"
        stacked_on = "base"
        stacked_type = "nested"
        help = "1. set up the work dir and extract sections/ from the document"
        description = "Set up the working directory and extract the document into sections/."
        arguments = [
            _OUTPUT_ARGUMENT,
            (
                ["document"],
                {
                    "help": "path to the book (epub, pdf, ...); optional when "
                    "the work dir already has a working_text",
                    "nargs": "?",
                },
            ),
            (
                ["--type"],
                {
                    "help": "what kind of text it is (default: monograph); remembered in "
                    f"the work dir's {TYPE_FILE}, so it is only needed once",
                    "dest": "type",
                    "choices": sorted(KINDS),
                },
            ),
        ]

    def _default(self):
        document = Path(self.app.pargs.document) if self.app.pargs.document else None
        if document is None:
            if self.app.pargs.output:
                link = Path(self.app.pargs.output) / WORKING_TEXT
                if link.exists():
                    document = link.resolve()
            if document is None:
                # cement's ArgumentHandler interface omits print_help; the argparse
                # handler actually in use is an ArgumentParser and has it.
                self.app.args.print_help()  # ty: ignore[unresolved-attribute]
                return
        elif not document.is_file():
            self.app.log.error(f"no such document: {document}")
            self.app.exit_code = 1
            return
        directory = Path(self.app.pargs.output or slugify(document.stem))
        if not _reconcile(self.app, document, directory):
            return
        if self.app.pargs.type:
            self._record_type(directory, self.app.pargs.type)
        _extract_phase(self.app, directory, document)

    def _record_type(self, directory: Path, name: str) -> None:
        try:
            before = load_type(directory).name
        except KindError:  # a damaged file, about to be replaced
            before = None
        record_type(directory, name)
        if before != name and any((directory / "redactions").glob("*/*.txt")):
            self.app.log.warning(
                f"the scripts in {directory / 'redactions'} were made for another kind of "
                f"text: run `lecturer redact -o {directory}` to replace them"
            )
