# Built-in text documents

The records capture form can create a UTF-8 `.txt` file from text entered in
the application. A document's **Edit text** action opens its current text
version. This editor is for plain text; it does not preserve rich formatting
or edit Word, Excel or PowerPoint files. Text must be nonempty and no larger
than 2 MiB. The standard capture form and metadata rules still apply.

Opening and saving require record edit access and a mutable document. Both
operations reject active legal holds, checkout and in-progress review; official,
archived and disposition records remain immutable. Retrieval verifies the
current version's inspection status and hash. Saving checks the version and
document revision again under a database lock. A mismatch rejects the save and
leaves the editor's text in place for recovery. An unchanged save creates no
version. A changed save requires a reason, goes through the existing version
service, retains previous versions, resets the current approval to draft,
extracts text subject to inspection policy, and records a version event.

The built-in editor is not a collaborative editor or an approved template
catalog. The local self-hosted Office integration now supports Word editing
and read-only Office previews. See [local Office operations](EDRMS_ONLYOFFICE_LOCAL.md)
for activation, fullscreen viewing and reviewing saved content changes.
