"""A sample lease bundled with the app, so LeaseLens can be tried without a lease of one's own.

``ftc-sample-rental-agreement.pdf`` is the U.S. Federal Trade Commission's sample rental agreement
(a work of the U.S. government, so in the public domain). Its names and figures are fictional.
"""

from importlib.resources import files

SAMPLE_FILENAME = "Sample lease (FTC).pdf"


def sample_lease() -> bytes:
    return files(__package__).joinpath("ftc-sample-rental-agreement.pdf").read_bytes()
