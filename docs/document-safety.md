# Document safety

PDF Workbench treats input documents, embedded files, metadata, forms, images, fonts, and malformed object graphs as untrusted. It writes a distinct output by default and does not overwrite an existing file unless the operator explicitly requests it. The operator must inspect the rendered result before relying on page order, visual appearance, permissions, encryption, signature preservation, or destructive transformations.

PDF Workbench is not a redaction tool, malware scanner, digital-signature validator, or archival-conformance suite. Removing visible content does not prove the bytes are absent. Rewriting a signed document may invalidate signatures. Encryption and permission behavior also depends on the consuming reader.

Documents are processed locally. The project does not send document contents or metadata to a service. Optional external programs such as OCR engines have their own security and privacy boundaries.
