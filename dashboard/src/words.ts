// The engine reports in its own log lines ("voices: stopped (attempt 3); waiting 20 min..."). The pages show these
// plain sentences instead; the exact line stays in the technical log. A line not listed here is shown as it came.
const LINES: [RegExp, string | ((m: RegExpExecArray) => string)][] = [
  [/^run started/i, "Starting."],
  [/^prepare: major story holes/i, "The story has holes that need fixing, so no voices were recorded. See the story check on the episode's page."],
  [/^prepare: the claude tool is not signed in/i, "The writer isn't signed in to Claude, so it had to stop."],
  [/^prepare: failed/i, "The story check didn't finish. Trying again in a few minutes."],
  [/^voices: all lines ready/i, "All voices are recorded. Drawing the video."],
  [/^voices: a cut failed/i, "One recording didn't come out right. Asking for it again."],
  [/^voices: re-recording/i, "Recording one voice again."],
  [/^voices: cuts keep failing/i, "The recordings kept failing, so it stopped to save the free allowance."],
  [/^voices: stopped .*waiting (\d+) min/i, (m) => `Waiting for the voice service. It tries again by itself in ${m[1]} minutes.`],
  [/^voices: gave up/i, "The voice service failed too many times, so it stopped."],
  [/^paint: gave up/i, "The pictures failed too many times, so it stopped."],
  [/^paint: .*waiting (\d+) min/i, (m) => `Waiting for the picture service. It tries again by itself in ${m[1]} minutes.`],
  [/^shorts: /i, "Picking the best moments for Shorts."],
  [/^render: drawing scene (\d+) of (\d+)/i, (m) => `Drawing scene ${m[1]} of ${m[2]}.`],
  [/^render: failed/i, "Drawing the video failed. The technical log has the details."],
  [/^render: the episode is ready.*could not be finished/i, "The episode is ready, but its Shorts could not be finished."],
  [/^render: the episode is ready/i, "The episode is ready."],
];

export function plain(detail: string): string {
  const line = String(detail ?? "").trim();
  for (const [re, words] of LINES) {
    const m = re.exec(line);
    if (m) return typeof words === "string" ? words : words(m);
  }
  return line;
}
