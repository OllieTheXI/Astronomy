# Local source documents

`manifest.json` is the portable registry for source documents. It records
stable document keys, bibliographic citations, optional relative file paths,
SHA-256 checksums, license/reuse notes, extraction state, and available
page/section locators. Records with a null relative path are metadata-only
references; they do not mean the source file has been copied. The manifest's
extraction state is the initial state; the database records current indexing
state.

The provided PDFs remain outside this repository. Their filenames and
metadata are recorded, but no machine-specific absolute paths or document
text are stored. The three study-guide PDFs have unverified reuse terms.
OpenStax Astronomy 2e is licensed CC BY-NC-SA 4.0; its 163 MB local copy is
not bundled. Newly registered NASA and journal references have unknown reuse
status and remain metadata-only; no text or images from them are indexed.
Check each document's license before copying it into this directory or
indexing its text.

To index a PDF when reuse is permitted:

1. Copy the permitted file under this directory and set `relative_path` to its
   path relative to `manifest.json` (for example, `pdfs/example.pdf`).
2. Record the SHA-256 checksum and verified license/reuse notes in the
   manifest; set `reuse_status` to `permitted` only when extraction and local
   storage are allowed.
3. Run `astrosolver --database astro.db register-sources`.
4. Run `astrosolver --database astro.db index-source <document_key>`.
5. Search offline with `astrosolver --database astro.db search-source-text
   "search terms"`.

The optional `astrosolver[sources]` extra installs the local PDF text
extractor. Scanned/image-only pages are not OCR-processed. SQLite FTS5 is used
when available; otherwise search uses a deterministic parameterized
case-insensitive substring fallback.
