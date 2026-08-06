# Restored skill extraction V3.2/V3.3

This package is the audited implementation behind the repaired-200 result:

- exact entity F1: 77.41%
- loose-boundary F1: 82.51%
- standard skill ID F1: 83.24%
- end-to-end canonical F1: 81.14%

The inference chain is: contextual dictionary candidates -> BGE candidates ->
full Flash open extraction -> selective Pro review -> per-entity verifier ->
academic-background gate -> confidence threshold 0.85.

The code was restored from the reversible 2026-08-02 experiment archive.  It is
not yet the production alias; the candidate main-flow adapter must call these
stages with raw JD fields only and keep evaluation separate.

The package prefers the original `sentence-transformers` runtime when present
and otherwise uses the project-cached FastEmbed ONNX model, so BGE recall remains
available in the maintained lightweight environment.
