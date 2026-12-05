import sys
from datetime import date
from pathlib import Path

from .flow import run
from .prompts import RichPrompts

sys.exit(0 if run(RichPrompts(), Path.cwd(), date.today()) else 1)
