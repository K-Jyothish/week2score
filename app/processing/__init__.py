"""PDF/ZIP processing engine.

Ported from the PDF_Practice_Platform.ipynb prototype (cells 3a-3d) and
extended for the web app:

* ``archive``    - safe upload intake (ZIP extraction with bomb / traversal guards)
* ``reader``     - PyMuPDF line reader (text, colour, position; headers removed)
* ``parser``     - question split, options, answers, explanations, figures
* ``references`` - options that refer to other options ("All of the above",
                   "Both A and C") so shuffling never changes their meaning
* ``pipeline``   - runs everything for one upload and assigns review statuses

The reader is the only module that talks to PyMuPDF text extraction, so an OCR
reader for scanned PDFs can be added later without touching the parser.
"""
