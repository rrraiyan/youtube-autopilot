"""What changes from genre to genre: the writer's craft rules, the genre judge, the director's pace, the faces each
character needs, and the default look. The Bangla comedy keeps its original wording exactly (see writers_room)."""

GENRES: dict[str, dict] = {
    "comedy": {
        "label": "Comedy",
        "engine": "the biggest laugh",
        "craft": [
            "A clear setup, escalation, the absurd moment played straight, and a payoff that lands in the last 3 lines; the final line is the biggest laugh.",
            "Every joke must come from character or situation. No puns for their own sake, no lecturing, no explaining the joke.",
        ],
        "judge_name": "humour",
        "judge": """You judge HUMOUR AND FRESHNESS. Be demanding: most first drafts deserve 5 to 7.
Check: is it actually funny line by line? Mark every joke that is a cliché, cheap, mean or unsophisticated. Is there
exactly one absurd escalation, played straight? Are jokes explained or repeated? Point to the weakest jokes and suggest
sharper, more specific ones.""",
        "pace": "brisk sitcom pace: lines land quickly, energy over pauses",
        "faces": ["neutral", "happy", "angry", "shocked", "worried", "smug"],
        "look": "bold flat-colour cartoon, clean black outlines, warm bright palette",
    },
    "horror": {
        "label": "Horror",
        "engine": "the final scare",
        "craft": [
            "Dread builds slowly from ordinary details; show less than you could; the threat is felt before it is seen.",
            "Every scene raises the danger or narrows the escape. One clear rule for the threat, set up early and paid off.",
            "The ending turns the screw: a last image or line that stays with the viewer. No gore for its own sake.",
        ],
        "judge_name": "dread",
        "judge": """You judge DREAD AND ATMOSPHERE. Be demanding: most first drafts deserve 5 to 7.
Check: does fear build scene by scene, or does it spike and fall flat? Is the threat shown too early or explained too
much? Are the scares earned by set-up, or cheap jump scares? Does the ending leave a lasting chill? Point to the
weakest moments and suggest more frightening, more specific ones.""",
        "pace": "tense, quiet, clipped delivery, breath held; fear rises through the scene",
        "faces": ["neutral", "uneasy", "scared", "terrified", "suspicious", "sad"],
        "look": "dark graphic-novel ink, heavy black lines, muted teal and amber, deep shadows",
    },
    "thriller": {
        "label": "Thriller",
        "engine": "the twist",
        "craft": [
            "A ticking clock or a clear stake from the first scene; every scene changes what the lead knows or risks.",
            "Plant the clues fairly so the twist surprises but makes sense on a second watch. Nobody acts stupidly to help the plot.",
            "End on the reversal or the cliff-hanger, in the last 3 lines.",
        ],
        "judge_name": "suspense",
        "judge": """You judge SUSPENSE AND PACE. Be demanding: most first drafts deserve 5 to 7.
Check: is there a clear stake and a clock? Does each scene raise it? Is the twist fair (clues planted) and surprising?
Does anyone act stupidly just to move the plot? Point to the slackest moments and suggest tighter ones.""",
        "pace": "taut and urgent: short lines, pressure under every word",
        "faces": ["neutral", "focused", "alarmed", "angry", "suspicious", "relieved"],
        "look": "cinematic graphic-novel, hard shadows, cold blue night palette with one warning red",
    },
    "psychological": {
        "label": "Psychological",
        "engine": "the reveal about the mind",
        "craft": [
            "Stay close to the lead's mind: what they believe, what they hide from themselves; let the viewer doubt what is real.",
            "Small wrong details accumulate; reality bends a little more each scene, never randomly.",
            "The ending reframes everything before it, and the clues were there all along.",
        ],
        "judge_name": "unease",
        "judge": """You judge UNEASE AND DEPTH. Be demanding: most first drafts deserve 5 to 7.
Check: do we feel the lead's inner state? Does doubt grow steadily and fairly? Is the reveal earned by clues, or a
cheat? Are the characters psychologically real, not types? Point to the flattest moments and suggest deeper ones.""",
        "pace": "measured and intimate: quiet, uncertain, the thought behind each line",
        "faces": ["neutral", "distant", "anxious", "afraid", "sad", "cold"],
        "look": "painterly surreal illustration, soft edges, desaturated palette with one sickly green accent",
    },
    "drama": {
        "label": "Drama",
        "engine": "the emotional turn",
        "craft": [
            "The lead wants something they cannot easily have; each scene costs them something.",
            "Conflict comes from people who are all a little right. Feelings are shown, not announced.",
            "The ending changes the lead: a decision, a loss or a reconciliation in the last 3 lines.",
        ],
        "judge_name": "heart",
        "judge": """You judge EMOTION AND TRUTH. Be demanding: most first drafts deserve 5 to 7.
Check: do we care about the lead by the end of the first scene? Is the conflict real on both sides? Are feelings
announced instead of shown? Does the ending move us and change someone? Point to the flattest moments.""",
        "pace": "natural and grounded: real pauses only where feeling needs them",
        "faces": ["neutral", "happy", "sad", "angry", "hurt", "hopeful"],
        "look": "warm painterly illustration, soft light, rich natural colours",
    },
}


def genre(name: str) -> dict:
    return GENRES.get(name, GENRES["drama"])
