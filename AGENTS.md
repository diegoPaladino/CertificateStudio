# Operational instructions

- Use VOLUNTEER MODE (AI Development Playbook v1.2): minimize additional financial costs with deterministic local processing and existing dependencies. When needed at session initialization, consult the central [AI Development Playbook](../../programas/DevTools-Python/AI_DEVELOPMENT_PLAYBOOK.md). Read selectively; avoid extensive reports and parallel agents. Do not use DevBridge for the Smart Adaptive Layout increment.
- Preserve existing user artwork, prompts and documents. Inspect before editing.
- Use PowerShell and `.venv/Scripts/python.exe`; do not update global packages.
- Keep rendering independent of CLI and future Streamlit UI.
- Keep content separate from layout. Use millimeters for geometry and points for typography.
- Preserve vector text, accents and aspect ratios. Reject overflow explicitly.
- Use synthetic fixtures only. Do not track real student data or output documents.
- Run ` .\.venv\Scripts\python.exe -m pytest -q` after engine changes and generate a demonstration PDF/PNG after layout changes.
- Use central DevBridge optionally when it provides clear technical benefit over conventional commands; invoke it with global Python and run the project interpreter as its child. Never copy or modify DevBridge here. Do not generate full reports by default.
- Keep local reports, evidence, logs and artifacts ignored. Review `git status` before staging.
- Keep background-specific layouts in ignored `templates/layouts/`, addressed by artwork SHA-256. Templates and diagnostic logs must never contain recipient text. Visual editing must not invoke PDF rendering; send drag coordinates only on release and retain ReportLab for explicit preview/export.
- Do not publish, push, force push, implement the full UI or batch generation without user scope.
