# Adding a channel or brand

1. Copy this `_template` folder to `profiles/<name>/` (a name with no leading underscore).
2. Edit `profile.toml`: set `kind` ("channel" or "brand"), `name`, voice and the rest; add a `[brand]` section for a brand.
3. Write `playbook.md`: the niche, audience, hook, story shape and rules; the writer and editor read all of it. Its "## Pictures" section is also given to the picture director and picture judge, so name the kind of pictures this niche needs there.
   Everything you leave out of `profile.toml` comes from `profiles/_shared.toml` (planning step, three reels, picture limits, pacing, photo style), so a new category starts at the same quality as the others.
4. Optional: put example scripts or hooks as text files in `examples/` (up to 3 are shown, 1500 characters each).
5. Run `python -m autopilot --profile <name> "<topic>"`; teach it later with `python -m autopilot.teach --profile <name> "lesson"`.
