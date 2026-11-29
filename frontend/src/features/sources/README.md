# sources

Project inputs supports pasting code and selecting multiple Python files.
Pending files can be edited or removed individually before batch validation.
The existing source API saves each accepted file independently, so failed
files can be corrected and retried. The uploaded-file list opens the saved
revision in the editor. Filenames are remembered by the current browser.

The editor shows line numbers and highlights the line reported by Python
validation. Successful saves show functions returned by the source API.
**Use in experiment** opens the setup wizard with that source selected.
