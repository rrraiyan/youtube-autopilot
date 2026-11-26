# Adding a channel or brand

1. Copy this `_template` folder to `profiles/<name>/` (a name with no leading underscore).
2. Edit `profile.toml`: set `kind` ("channel" or "brand"), `name`, voice and the rest; add a `[brand]` section for a brand.
3. Write `playbook.md`: the niche, audience, story shape and rules; the writer and editor read all of it.
4. Optional: put example scripts or hooks as text files in `examples/` (up to 3 are shown, 1500 characters each).
5. Run `python -m autopilot --profile <name> "<topic>"`; teach it later with `python -m autopilot.teach --profile <name> "lesson"`.
