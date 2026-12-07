# Document safety

PDF Workbench treats input documents, embedded files, metadata, forms, images, fonts, and malformed object graphs as untrusted. It writes a distinct output by default and does not overwrite an existing file unless the operator explicitly requests it. The operator must inspect the rendered result before relying on page order, visual appearance, permissions, encryption, signature preservation, or destructive transformations.

The `--overwrite` flag applies to the selected PDF, not its audit history. If `packet_audit.csv` already exists, the next audit is saved as `packet_audit_2.csv`, then `packet_audit_3.csv`, and so on. Each record names the PDF actually written; older audits describe earlier runs, not necessarily the current contents of a replaced PDF.

Operations using the standard PDF writer finish and close a temporary file before replacing the destination. A write or close error, or cancellation before replacement, leaves the last good PDF untouched and does not publish a partial new PDF. This is not a power-loss guarantee. A link to a regular file updates the linked target; for a special file or a file with multiple hard links, choose a different output name. Overwrites preserve ordinary permission bits but replace the file itself. On POSIX, an ownership change or a detected custom POSIX access ACL is refused. Other platform-specific metadata is not guaranteed to carry over; use a new output name if it matters.

PDF Workbench is not a redaction tool, malware scanner, digital-signature validator, or archival-conformance suite. Removing visible content does not prove the bytes are absent. Rewriting a signed document may invalidate signatures. Encryption and permission behavior also depends on the consuming reader.

Documents are processed locally. The project does not send document contents or metadata to a service. Optional external programs such as OCR engines have their own security and privacy boundaries.
