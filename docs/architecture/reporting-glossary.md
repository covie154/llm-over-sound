# Reporting pipeline glossary

- **Adapter:** Maps a transport to the shared pipeline contract.
- **Application service:** Runs the fixed workflow without transport behavior.
- **Audit log:** Optional clinical log with source evidence. Disabled by default.
- **Clarification:** A question caused by ambiguity, contradiction, or important missing information. It follows the impression.
- **Comparison:** Prior studies identified in the draft. The pipeline does not invent them.
- **Deterministic rendering:** Template expansion with validated data and Python code.
- **Findings:** Anatomical observations mapped to template fields.
- **Interpolate normal:** Opt-in use of template-authored normal text for undocumented fields.
- **Laterality:** The left or right side. The pipeline cannot infer or change it.
- **Operational metadata:** Non-clinical run data, such as model, duration, tokens, retries, and warnings.
- **Protocol:** Acquisition details included in the technique section.
- **Source evidence:** A draft span supporting an extraction. It can enter the audit log but not the API result.
- **STE-flavored language:** Concise English based on ASD-STE100 structural rules. This is not certified compliance.
- **Study type:** A template identity or alias supplied by the caller or selected from the closed registry.
- **Undocumented field:** A field absent from the draft. It renders as `__NOT_DOCUMENTED__` when interpolation is off.
