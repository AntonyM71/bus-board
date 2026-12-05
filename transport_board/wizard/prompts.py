"""The terminal side of the wizard: questionary for questions, rich for output."""
from contextlib import contextmanager

import questionary
from rich.console import Console
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn


def _answer(question):
    # unsafe_ask lets Ctrl+C (KeyboardInterrupt) and Ctrl+D (EOFError) through to flow.run,
    # which says "Cancelled"; ask() would print its own message and turn Ctrl+C into None.
    return question.unsafe_ask()


class RichPrompts:
    def __init__(self):
        self._console = Console()

    def say(self, message):
        self._console.print(message, markup=False)

    def text(self, message, default=""):
        return _answer(questionary.text(message, default=default))

    def secret(self, message):
        return _answer(questionary.password(message))

    def confirm(self, message, default):
        return _answer(questionary.confirm(message, default=default))

    def select(self, message, choices):
        return _answer(questionary.select(message, [questionary.Choice(l, v) for l, v in choices]))

    def checkbox(self, message, choices):
        return _answer(questionary.checkbox(message, [questionary.Choice(l, v) for l, v in choices]))

    @contextmanager
    def progress(self, message):
        with Progress(TextColumn("{task.description}"), BarColumn(), DownloadColumn(),
                      console=self._console) as bar:
            task = bar.add_task(message, total=None)
            yield lambda done, total: bar.update(task, completed=done, total=total)
