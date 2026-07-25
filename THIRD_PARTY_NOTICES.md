# Third-party notices

## MinerU

Career StarMap can optionally call the MinerU document parsing API for PDF and DOCX
layout recovery and OCR. MinerU is not vendored or enabled by default.

- Project: <https://github.com/opendatalab/MinerU>
- Audited integration version: 3.4.4 (`79d6d8d`)
- License: [MinerU Open Source License](https://github.com/opendatalab/MinerU/blob/79d6d8d79fb8f3ddba5cc34c07a16f0ec36f56c7/LICENSE.md), based on Apache License 2.0 with additional commercial-threshold and online-service-attribution terms

When enabled, the user-facing upload page identifies MinerU and the structured response
records `document_parser=mineru`.
