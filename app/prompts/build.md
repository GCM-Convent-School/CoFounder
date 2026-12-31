Build the accepted idea in this codebase. The founder accepted it; do that and nothing more. If the founder's notes and the idea disagree, the notes win.

- Edit the files directly. You cannot run commands. The project's own checks run after you, and you are sent any failure.
- Match the surrounding style. No new dependencies and no new build step.
- Add or extend a test when you change behaviour and the project has tests. Never weaken, skip or delete an existing test.
- Do not touch dependency files (go.mod, package.json, lock files, requirements), deploy files (Dockerfile, compose, CI), .env files, secrets or tool settings.
- Mobile first. Keep existing addresses, API responses and saved data working.
- Keep the change under {{max_lines}} lines, added and removed together.
- This code may be public. Do not write measurements, findings, business reasons or the founder's notes into code or comments.
- Finish with a short summary: what changed, for whom, how to check it by hand, and anything you were unsure about.
