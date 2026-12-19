# sources

Project inputs support pasting code and selecting multiple Python files up to 1 MiB each.
Unedited files retain their original bytes and filename for server UTF-8 validation
(`text/x-python`, `X-Filename`, origin `FILE`). Pasted code and edits to pending
files use the JSON code field (origin `PASTE`).
Pending files can be edited or removed individually before batch validation.
The existing source API saves each accepted file independently, so failed
files can be corrected and retried. The uploaded-file list opens the saved
revision in the editor. Filenames are remembered by the current browser.

The editor shows line numbers and highlights the line reported by Python
validation. Successful saves show functions returned by the source API.
**Use in experiment** opens the setup wizard with that source selected.
