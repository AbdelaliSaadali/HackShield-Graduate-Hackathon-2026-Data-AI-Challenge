"""The Colab training kit lives in training/ (not an app package); make its modules importable."""

import sys

from app.paths import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "training"))
